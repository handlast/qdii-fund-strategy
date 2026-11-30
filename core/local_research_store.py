"""Append-only local research acquisition storage.

The store keeps source bytes immutable and puts queryable research metadata in
SQLite.  It is deliberately source-agnostic: adapters for an API, database
export, Excel workbook, or official download can use the same persistence
contract without making the store itself an approval decision.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent.parent
STORE_ENV = "FINANCE_RESEARCH_STORE"
DEFAULT_STORE_ROOT = ROOT / "data" / "research" / "persistent_store"
SCHEMA_VERSION = "local-research-store-v1"

OBSERVATION_STATUSES = frozenset(
    {"success", "http_error", "transport_error", "blocked", "parse_error"}
)
ROUND_STATUSES = frozenset({"open", "closed"})
LICENSE_STATUSES = frozenset({"verified", "unknown", "restricted", "not_applicable"})


class LocalResearchStoreError(ValueError):
    """Raised when a persistence contract is invalid."""


class LocalResearchStoreConflictError(LocalResearchStoreError):
    """Raised when immutable metadata conflicts with an existing record."""


@dataclass(frozen=True)
class StoredObservation:
    observation_id: str
    round_id: str
    raw_sha256: str | None
    status: str


def _json_default(value: object) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(f"value is not JSON serializable: {value!r}")


def canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=_json_default,
    )


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _required_text(value: object, field: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise LocalResearchStoreError(f"{field} is required")
    return text


def _field_set(fields: Sequence[object] | str) -> tuple[str, ...]:
    if isinstance(fields, str):
        fields = (fields,)
    values = sorted({_required_text(field, "field name") for field in fields})
    if not values:
        raise LocalResearchStoreError("field_set must not be empty")
    return tuple(values)


def _valid_sha256(value: object) -> str:
    text = _required_text(value, "sha256").lower()
    if len(text) != 64 or any(char not in "0123456789abcdef" for char in text):
        raise LocalResearchStoreError(f"invalid sha256: {value!r}")
    return text


def _safe_relative_path(value: Path | str) -> str:
    text = str(value or "").strip()
    path = Path(text)
    if not text or path == Path(".") or path.is_absolute() or ".." in path.parts:
        raise LocalResearchStoreError(f"path must stay inside the store: {value!r}")
    return path.as_posix()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS acquisition_rounds (
    round_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    source_version TEXT NOT NULL,
    provider TEXT NOT NULL,
    retrieval_method TEXT NOT NULL,
    authorization_ref TEXT NOT NULL,
    license_status TEXT NOT NULL,
    license_locator TEXT NOT NULL,
    scope_json TEXT NOT NULL,
    field_schema_json TEXT NOT NULL,
    manifest_json TEXT NOT NULL,
    manifest_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    research_only INTEGER NOT NULL DEFAULT 1,
    gate_unlock INTEGER NOT NULL DEFAULT 0,
    production_allowed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS raw_objects (
    object_sha256 TEXT PRIMARY KEY,
    relative_path TEXT NOT NULL UNIQUE,
    byte_length INTEGER NOT NULL,
    media_type TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS acquisition_attempts (
    attempt_id TEXT PRIMARY KEY,
    round_id TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_key TEXT NOT NULL,
    request_fingerprint TEXT NOT NULL,
    attempt_no INTEGER NOT NULL,
    status TEXT NOT NULL,
    endpoint TEXT NOT NULL,
    method TEXT NOT NULL,
    error_type TEXT NOT NULL,
    error_message TEXT NOT NULL,
    requested_at TEXT NOT NULL,
    FOREIGN KEY (round_id) REFERENCES acquisition_rounds(round_id)
);

CREATE TABLE IF NOT EXISTS observations (
    observation_id TEXT PRIMARY KEY,
    round_id TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_key TEXT NOT NULL,
    window_start TEXT NOT NULL,
    window_end TEXT NOT NULL,
    as_of TEXT NOT NULL,
    field_set_json TEXT NOT NULL,
    endpoint TEXT NOT NULL,
    method TEXT NOT NULL,
    status TEXT NOT NULL,
    http_status INTEGER,
    retrieved_at TEXT NOT NULL,
    raw_sha256 TEXT,
    response_meta_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (round_id) REFERENCES acquisition_rounds(round_id),
    FOREIGN KEY (raw_sha256) REFERENCES raw_objects(object_sha256)
);

CREATE INDEX IF NOT EXISTS observations_lookup
    ON observations(round_id, entity_type, entity_key, status);

CREATE TABLE IF NOT EXISTS facts (
    fact_id TEXT PRIMARY KEY,
    observation_id TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_key TEXT NOT NULL,
    field_name TEXT NOT NULL,
    value_json TEXT NOT NULL,
    semantic_status TEXT NOT NULL,
    parser_id TEXT NOT NULL,
    parser_version TEXT NOT NULL,
    locator TEXT NOT NULL,
    fact_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (observation_id) REFERENCES observations(observation_id),
    UNIQUE (observation_id, field_name, parser_id, parser_version, fact_sha256)
);

CREATE INDEX IF NOT EXISTS facts_lookup
    ON facts(entity_type, entity_key, field_name, semantic_status);

CREATE TABLE IF NOT EXISTS research_views (
    view_id TEXT PRIMARY KEY,
    view_type TEXT NOT NULL,
    selector_json TEXT NOT NULL,
    input_fingerprint TEXT NOT NULL,
    input_observation_ids_json TEXT NOT NULL,
    field_set_json TEXT NOT NULL,
    code_version TEXT NOT NULL,
    output_relative_path TEXT NOT NULL,
    output_sha256 TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


class LocalResearchStore:
    """SQLite catalog plus a content-addressed immutable object directory."""

    def __init__(self, root: Path | str | None = None) -> None:
        configured = os.environ.get(STORE_ENV)
        self.root = Path(root or configured or DEFAULT_STORE_ROOT).resolve()
        self.db_path = self.root / "catalog.sqlite3"
        self.objects_dir = self.root / "objects"
        self.initialize()

    def _connect(self) -> sqlite3.Connection:
        self.root.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(str(self.db_path), timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=30000")
        connection.execute("PRAGMA journal_mode=WAL")
        return connection

    def initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(SCHEMA_SQL)
            prior = connection.execute(
                "SELECT value FROM schema_meta WHERE key = 'schema_version'"
            ).fetchone()
            if prior is not None and prior["value"] != SCHEMA_VERSION:
                raise LocalResearchStoreError(
                    f"unsupported store schema: {prior['value']} != {SCHEMA_VERSION}"
                )
            connection.execute(
                "INSERT OR IGNORE INTO schema_meta(key, value) VALUES (?, ?)",
                ("schema_version", SCHEMA_VERSION),
            )

    def _round_row(self, round_id: str) -> sqlite3.Row:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM acquisition_rounds WHERE round_id = ?", (round_id,)
            ).fetchone()
        if row is None:
            raise LocalResearchStoreError(f"round not found: {round_id}")
        return row

    def _open_round(self, round_id: str) -> sqlite3.Row:
        row = self._round_row(round_id)
        if row["status"] != "open":
            raise LocalResearchStoreError(f"round is closed: {round_id}")
        return row

    def _store_path(self, relative_path: Path | str, *, kind: str) -> Path:
        relative = _safe_relative_path(relative_path)
        candidate = (self.root / relative).resolve()
        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise LocalResearchStoreError(
                f"{kind} path escapes the store: {relative_path!r}"
            ) from exc
        return candidate

    def register_round(
        self,
        round_id: str,
        *,
        source_id: str,
        source_version: str,
        provider: str,
        retrieval_method: str,
        authorization_ref: str,
        license_status: str,
        license_locator: str = "",
        scope: Mapping[str, Any],
        field_schema: Mapping[str, Any],
        status: str = "open",
        manifest_hash: str | None = None,
    ) -> dict[str, Any]:
        round_id = _required_text(round_id, "round_id")
        source_id = _required_text(source_id, "source_id")
        source_version = _required_text(source_version, "source_version")
        provider = _required_text(provider, "provider")
        retrieval_method = _required_text(retrieval_method, "retrieval_method")
        authorization_ref = _required_text(authorization_ref, "authorization_ref")
        license_status = _required_text(license_status, "license_status")
        if license_status not in LICENSE_STATUSES:
            raise LocalResearchStoreError(f"invalid license_status: {license_status}")
        if status not in ROUND_STATUSES:
            raise LocalResearchStoreError(f"invalid round status: {status}")
        if not isinstance(scope, Mapping) or not isinstance(field_schema, Mapping):
            raise LocalResearchStoreError("scope and field_schema must be mappings")

        manifest = {
            "schema_version": SCHEMA_VERSION,
            "round_id": round_id,
            "source_id": source_id,
            "source_version": source_version,
            "provider": provider,
            "retrieval_method": retrieval_method,
            "authorization_ref": authorization_ref,
            "license_status": license_status,
            "license_locator": str(license_locator or ""),
            "scope": dict(scope),
            "field_schema": dict(field_schema),
            "research_only": True,
            "gate_unlock": False,
            "production_allowed": False,
        }
        computed_hash = sha256_bytes(canonical_json(manifest).encode("utf-8"))
        if manifest_hash is not None and _valid_sha256(manifest_hash) != computed_hash:
            raise LocalResearchStoreConflictError("manifest_hash does not match manifest")
        manifest_json = canonical_json(manifest)
        created_at = _now()

        with self._connect() as connection:
            prior = connection.execute(
                "SELECT * FROM acquisition_rounds WHERE round_id = ?", (round_id,)
            ).fetchone()
            if prior is not None:
                immutable = (
                    "source_id",
                    "source_version",
                    "provider",
                    "retrieval_method",
                    "authorization_ref",
                    "license_status",
                    "license_locator",
                    "scope_json",
                    "field_schema_json",
                    "manifest_json",
                    "manifest_hash",
                )
                expected = {
                    "source_id": source_id,
                    "source_version": source_version,
                    "provider": provider,
                    "retrieval_method": retrieval_method,
                    "authorization_ref": authorization_ref,
                    "license_status": license_status,
                    "license_locator": str(license_locator or ""),
                    "scope_json": canonical_json(dict(scope)),
                    "field_schema_json": canonical_json(dict(field_schema)),
                    "manifest_json": manifest_json,
                    "manifest_hash": computed_hash,
                }
                if any(prior[field] != expected[field] for field in immutable):
                    raise LocalResearchStoreConflictError(
                        f"round metadata conflict: {round_id}"
                    )
                return self.get_round(round_id)
            connection.execute(
                """INSERT INTO acquisition_rounds
                (round_id, source_id, source_version, provider, retrieval_method,
                 authorization_ref, license_status, license_locator, scope_json,
                 field_schema_json, manifest_json, manifest_hash, status,
                 research_only, gate_unlock, production_allowed, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 0, 0, ?)""",
                (
                    round_id,
                    source_id,
                    source_version,
                    provider,
                    retrieval_method,
                    authorization_ref,
                    license_status,
                    str(license_locator or ""),
                    canonical_json(dict(scope)),
                    canonical_json(dict(field_schema)),
                    manifest_json,
                    computed_hash,
                    status,
                    created_at,
                ),
            )
        return self.get_round(round_id)

    def get_round(self, round_id: str) -> dict[str, Any]:
        row = self._round_row(_required_text(round_id, "round_id"))
        result = dict(row)
        for field in ("scope_json", "field_schema_json", "manifest_json"):
            result[field[:-5] if field.endswith("_json") else field] = json.loads(
                result.pop(field)
            )
        result.update(
            {
                "research_only": bool(result["research_only"]),
                "gate_unlock": bool(result["gate_unlock"]),
                "production_allowed": bool(result["production_allowed"]),
            }
        )
        return result

    def close_round(self, round_id: str) -> dict[str, Any]:
        round_id = _required_text(round_id, "round_id")
        with self._connect() as connection:
            row = connection.execute(
                "SELECT status FROM acquisition_rounds WHERE round_id = ?", (round_id,)
            ).fetchone()
            if row is None:
                raise LocalResearchStoreError(f"round not found: {round_id}")
            connection.execute(
                "UPDATE acquisition_rounds SET status = 'closed' WHERE round_id = ?",
                (round_id,),
            )
        return self.get_round(round_id)

    def record_attempt(
        self,
        round_id: str,
        *,
        entity_type: str,
        entity_key: str,
        request_fingerprint: str,
        attempt_no: int = 1,
        status: str,
        endpoint: str = "",
        method: str = "GET",
        error_type: str = "",
        error_message: str = "",
        requested_at: str | None = None,
    ) -> str:
        self._open_round(_required_text(round_id, "round_id"))
        entity_type = _required_text(entity_type, "entity_type")
        entity_key = _required_text(entity_key, "entity_key")
        request_fingerprint = _required_text(
            request_fingerprint, "request_fingerprint"
        )
        if attempt_no < 1:
            raise LocalResearchStoreError("attempt_no must be positive")
        if status not in OBSERVATION_STATUSES:
            raise LocalResearchStoreError(f"invalid attempt status: {status}")
        payload = {
            "round_id": round_id,
            "entity_type": entity_type,
            "entity_key": entity_key,
            "request_fingerprint": request_fingerprint,
            "attempt_no": attempt_no,
            "status": status,
        }
        attempt_id = sha256_bytes(canonical_json(payload).encode("utf-8"))
        with self._connect() as connection:
            connection.execute(
                """INSERT OR IGNORE INTO acquisition_attempts
                (attempt_id, round_id, entity_type, entity_key,
                 request_fingerprint, attempt_no, status, endpoint, method,
                 error_type, error_message, requested_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    attempt_id,
                    round_id,
                    entity_type,
                    entity_key,
                    request_fingerprint,
                    attempt_no,
                    status,
                    str(endpoint or ""),
                    str(method or "GET").upper(),
                    str(error_type or ""),
                    str(error_message or ""),
                    requested_at or _now(),
                ),
            )
        return attempt_id

    def _store_object(self, body: bytes, *, media_type: str) -> str:
        digest = sha256_bytes(body)
        target = self.objects_dir / digest[:2] / f"{digest}.blob"
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if target.read_bytes() != body:
                raise LocalResearchStoreConflictError(
                    f"content-addressed object conflict: {digest}"
                )
        else:
            temporary: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="wb", dir=target.parent, prefix=f".{digest}.", delete=False
                ) as handle:
                    temporary = Path(handle.name)
                    handle.write(body)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, target)
            finally:
                if temporary is not None and temporary.exists():
                    temporary.unlink()
        with self._connect() as connection:
            connection.execute(
                """INSERT OR IGNORE INTO raw_objects
                (object_sha256, relative_path, byte_length, media_type, created_at)
                VALUES (?, ?, ?, ?, ?)""",
                (
                    digest,
                    target.relative_to(self.root).as_posix(),
                    len(body),
                    str(media_type or "application/octet-stream"),
                    _now(),
                ),
            )
        return digest

    def _object_exists(self, digest: str) -> bool:
        digest = _valid_sha256(digest)
        with self._connect() as connection:
            row = connection.execute(
                "SELECT relative_path FROM raw_objects WHERE object_sha256 = ?",
                (digest,),
            ).fetchone()
        if row is None:
            return False
        return self._store_path(row["relative_path"], kind="raw object").is_file()

    def record_observation(
        self,
        round_id: str,
        *,
        entity_type: str,
        entity_key: str,
        field_set: Sequence[object] | str,
        window_start: str = "",
        window_end: str = "",
        as_of: str = "",
        endpoint: str = "",
        method: str = "GET",
        status: str,
        body: bytes | None = None,
        raw_sha256: str | None = None,
        media_type: str = "application/octet-stream",
        http_status: int | None = None,
        response_meta: Mapping[str, Any] | None = None,
        retrieved_at: str | None = None,
    ) -> StoredObservation:
        self._open_round(_required_text(round_id, "round_id"))
        entity_type = _required_text(entity_type, "entity_type")
        entity_key = _required_text(entity_key, "entity_key")
        fields = _field_set(field_set)
        if status not in OBSERVATION_STATUSES:
            raise LocalResearchStoreError(f"invalid observation status: {status}")
        if body is not None:
            digest = self._store_object(body, media_type=media_type)
            if raw_sha256 is not None and _valid_sha256(raw_sha256) != digest:
                raise LocalResearchStoreConflictError("raw_sha256 does not match body")
        elif raw_sha256 is not None:
            digest = _valid_sha256(raw_sha256)
            if not self._object_exists(digest):
                raise LocalResearchStoreError(
                    f"cannot reference unknown raw object: {digest}"
                )
        else:
            digest = None
        if status == "success" and digest is None:
            raise LocalResearchStoreError("successful observation requires raw bytes")

        method = str(method or "GET").upper()
        response_meta_json = canonical_json(dict(response_meta or {}))
        identity = {
            "round_id": round_id,
            "entity_type": entity_type,
            "entity_key": entity_key,
            "window_start": str(window_start or ""),
            "window_end": str(window_end or ""),
            "as_of": str(as_of or ""),
            "field_set": list(fields),
            "endpoint": str(endpoint or ""),
            "method": method,
            "status": status,
            "http_status": http_status,
            "raw_sha256": digest,
        }
        observation_id = sha256_bytes(canonical_json(identity).encode("utf-8"))
        retrieved_at_value = retrieved_at or _now()
        created_at = _now()
        with self._connect() as connection:
            values = {
                "round_id": round_id,
                "entity_type": entity_type,
                "entity_key": entity_key,
                "window_start": str(window_start or ""),
                "window_end": str(window_end or ""),
                "as_of": str(as_of or ""),
                "field_set_json": canonical_json(list(fields)),
                "endpoint": str(endpoint or ""),
                "method": method,
                "status": status,
                "http_status": http_status,
                "raw_sha256": digest,
                "response_meta_json": response_meta_json,
            }
            prior = connection.execute(
                "SELECT * FROM observations WHERE observation_id = ?",
                (observation_id,),
            ).fetchone()
            if prior is not None:
                if any(prior[field] != value for field, value in values.items()):
                    raise LocalResearchStoreConflictError(
                        f"observation conflict: {observation_id}"
                    )
            else:
                connection.execute(
                    """INSERT INTO observations
                    (observation_id, round_id, entity_type, entity_key,
                     window_start, window_end, as_of, field_set_json, endpoint,
                     method, status, http_status, retrieved_at, raw_sha256,
                     response_meta_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        observation_id,
                        values["round_id"],
                        values["entity_type"],
                        values["entity_key"],
                        values["window_start"],
                        values["window_end"],
                        values["as_of"],
                        values["field_set_json"],
                        values["endpoint"],
                        values["method"],
                        values["status"],
                        values["http_status"],
                        retrieved_at_value,
                        values["raw_sha256"],
                        values["response_meta_json"],
                        created_at,
                    ),
                )
        return StoredObservation(observation_id, round_id, digest, status)

    def record_fact(
        self,
        observation_id: str,
        *,
        field_name: str,
        value: Any,
        semantic_status: str = "observed",
        parser_id: str,
        parser_version: str,
        locator: str = "",
    ) -> str:
        observation_id = _required_text(observation_id, "observation_id")
        field_name = _required_text(field_name, "field_name")
        parser_id = _required_text(parser_id, "parser_id")
        parser_version = _required_text(parser_version, "parser_version")
        with self._connect() as connection:
            observation = connection.execute(
                "SELECT entity_type, entity_key, status FROM observations WHERE observation_id = ?",
                (observation_id,),
            ).fetchone()
            if observation is None:
                raise LocalResearchStoreError(
                    f"observation not found: {observation_id}"
                )
            if observation["status"] != "success":
                raise LocalResearchStoreError(
                    "facts may only be attached to successful observations"
                )
            value_json = canonical_json(value)
            fact_hash = sha256_bytes(
                canonical_json(
                    {
                        "observation_id": observation_id,
                        "field_name": field_name,
                        "value_json": value_json,
                        "semantic_status": semantic_status,
                        "parser_id": parser_id,
                        "parser_version": parser_version,
                        "locator": str(locator or ""),
                    }
                ).encode("utf-8")
            )
            fact_id = fact_hash
            connection.execute(
                """INSERT OR IGNORE INTO facts
                (fact_id, observation_id, entity_type, entity_key, field_name,
                 value_json, semantic_status, parser_id, parser_version,
                 locator, fact_sha256, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    fact_id,
                    observation_id,
                    observation["entity_type"],
                    observation["entity_key"],
                    field_name,
                    value_json,
                    str(semantic_status or "observed"),
                    parser_id,
                    parser_version,
                    str(locator or ""),
                    fact_hash,
                    _now(),
                ),
            )
        return fact_id

    def _matching_observations(
        self,
        *,
        source_id: str,
        source_version: str,
        entity_type: str,
        entity_key: str,
        window_start: str = "",
        window_end: str = "",
        as_of: str = "",
    ) -> list[sqlite3.Row]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT o.*, r.source_id, r.source_version
                FROM observations AS o
                JOIN acquisition_rounds AS r ON r.round_id = o.round_id
                WHERE r.source_id = ? AND r.source_version = ?
                  AND o.entity_type = ? AND o.entity_key = ?
                  AND o.status = 'success'""",
                (source_id, source_version, entity_type, entity_key),
            ).fetchall()
        result = []
        for row in rows:
            if as_of and row["as_of"] != as_of:
                continue
            if window_start or window_end:
                if not window_start or not window_end:
                    continue
                if not row["window_start"] or not row["window_end"]:
                    continue
                if row["window_start"] > window_start or row["window_end"] < window_end:
                    continue
            result.append(row)
        return result

    def find_reusable_observations(
        self,
        *,
        source_id: str,
        source_version: str,
        entity_type: str,
        entity_key: str,
        window_start: str = "",
        window_end: str = "",
        as_of: str = "",
    ) -> list[dict[str, Any]]:
        rows = self._matching_observations(
            source_id=source_id,
            source_version=source_version,
            entity_type=entity_type,
            entity_key=entity_key,
            window_start=window_start,
            window_end=window_end,
            as_of=as_of,
        )
        return [
            {
                "observation_id": row["observation_id"],
                "round_id": row["round_id"],
                "field_set": json.loads(row["field_set_json"]),
                "window_start": row["window_start"],
                "window_end": row["window_end"],
                "as_of": row["as_of"],
                "raw_sha256": row["raw_sha256"],
                "endpoint": row["endpoint"],
                "retrieved_at": row["retrieved_at"],
            }
            for row in rows
        ]

    def available_fields(self, **query: str) -> set[str]:
        rows = self._matching_observations(**query)
        values = {
            field
            for row in rows
            for field in json.loads(row["field_set_json"])
        }
        observation_ids = [row["observation_id"] for row in rows]
        if observation_ids:
            placeholders = ",".join("?" for _ in observation_ids)
            with self._connect() as connection:
                fact_rows = connection.execute(
                    f"SELECT field_name FROM facts WHERE observation_id IN ({placeholders})",
                    observation_ids,
                ).fetchall()
            values.update(str(row["field_name"]) for row in fact_rows)
        return values

    def missing_fields(
        self,
        requested_fields: Sequence[object] | str,
        **query: str,
    ) -> list[str]:
        requested = set(_field_set(requested_fields))
        return sorted(requested - self.available_fields(**query))

    def read_object(self, object_sha256: str) -> bytes:
        digest = _valid_sha256(object_sha256)
        with self._connect() as connection:
            row = connection.execute(
                "SELECT relative_path FROM raw_objects WHERE object_sha256 = ?",
                (digest,),
            ).fetchone()
        if row is None:
            raise LocalResearchStoreError(f"raw object not found: {digest}")
        path = self._store_path(row["relative_path"], kind="raw object")
        if not path.is_file():
            raise LocalResearchStoreError(f"raw object file missing: {path}")
        body = path.read_bytes()
        if sha256_bytes(body) != digest:
            raise LocalResearchStoreConflictError(f"raw object hash mismatch: {digest}")
        return body

    def register_view(
        self,
        view_id: str,
        *,
        view_type: str,
        selector: Mapping[str, Any],
        input_observation_ids: Sequence[str],
        field_set: Sequence[object] | str,
        code_version: str,
        output_relative_path: Path | str,
        output_sha256: str,
        status: str = "research_only",
    ) -> str:
        view_id = _required_text(view_id, "view_id")
        view_type = _required_text(view_type, "view_type")
        code_version = _required_text(code_version, "code_version")
        relative_path = _safe_relative_path(output_relative_path)
        output_sha256 = _valid_sha256(output_sha256)
        output_path = self._store_path(relative_path, kind="view output")
        if not output_path.is_file():
            raise LocalResearchStoreError(f"view output file missing: {output_path}")
        if sha256_bytes(output_path.read_bytes()) != output_sha256:
            raise LocalResearchStoreConflictError(
                f"view output hash mismatch: {relative_path}"
            )
        observation_ids = sorted(
            {_required_text(value, "observation_id") for value in input_observation_ids}
        )
        if not observation_ids:
            raise LocalResearchStoreError("a research view needs input observations")
        fields = _field_set(field_set)
        with self._connect() as connection:
            found = connection.execute(
                "SELECT observation_id, status FROM observations WHERE observation_id IN (%s)"
                % ",".join("?" for _ in observation_ids),
                observation_ids,
            ).fetchall()
            if len(found) != len(observation_ids):
                raise LocalResearchStoreError("view references an unknown observation")
            if any(row["status"] != "success" for row in found):
                raise LocalResearchStoreError(
                    "research views may only use successful observations"
                )
        input_fingerprint = sha256_bytes(
            canonical_json(observation_ids).encode("utf-8")
        )
        with self._connect() as connection:
            prior = connection.execute(
                "SELECT * FROM research_views WHERE view_id = ?", (view_id,)
            ).fetchone()
            if prior is not None:
                if prior["input_fingerprint"] != input_fingerprint or any(
                    prior[field] != value
                    for field, value in (
                        ("view_type", view_type),
                        ("selector_json", canonical_json(dict(selector))),
                        ("input_observation_ids_json", canonical_json(observation_ids)),
                        ("field_set_json", canonical_json(list(fields))),
                        ("code_version", code_version),
                        ("output_relative_path", relative_path),
                        ("output_sha256", output_sha256),
                        ("status", status),
                    )
                ):
                    raise LocalResearchStoreConflictError(f"view conflict: {view_id}")
                return view_id
            connection.execute(
                """INSERT INTO research_views
                (view_id, view_type, selector_json, input_fingerprint,
                 input_observation_ids_json, field_set_json, code_version,
                 output_relative_path, output_sha256, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    view_id,
                    view_type,
                    canonical_json(dict(selector)),
                    input_fingerprint,
                    canonical_json(observation_ids),
                    canonical_json(list(fields)),
                    code_version,
                    relative_path,
                    output_sha256,
                    status,
                    _now(),
                ),
            )
        return view_id

    def list_views(
        self,
        *,
        view_type: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        """List immutable research views for a read-only resolver.

        The output path and hash are returned exactly as registered.  Callers
        still need to verify the file bytes before using a view; this method
        only provides catalog discovery and never treats a view as approved
        data.
        """

        clauses: list[str] = []
        parameters: list[str] = []
        if view_type:
            clauses.append("view_type = ?")
            parameters.append(str(view_type))
        if status:
            clauses.append("status = ?")
            parameters.append(str(status))
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM research_views"
                f"{where} ORDER BY created_at, view_id",
                parameters,
            ).fetchall()
        result: list[dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["selector"] = json.loads(item.pop("selector_json"))
            item["input_observation_ids"] = json.loads(
                item.pop("input_observation_ids_json")
            )
            item["field_set"] = json.loads(item.pop("field_set_json"))
            result.append(item)
        return result

    def observation_round_ids(
        self, observation_ids: Sequence[object]
    ) -> dict[str, str]:
        """Return the acquisition round for each referenced observation.

        Input-set resolvers use this to keep a group of files on one
        immutable acquisition round instead of mixing independently newest
        files from different imports.
        """

        ids = sorted(
            {_required_text(value, "observation_id") for value in observation_ids}
        )
        if not ids:
            raise LocalResearchStoreError("observation_ids must not be empty")
        placeholders = ",".join("?" for _ in ids)
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT observation_id, round_id, status FROM observations "
                f"WHERE observation_id IN ({placeholders})",
                ids,
            ).fetchall()
        result = {str(row["observation_id"]): str(row["round_id"]) for row in rows}
        if len(result) != len(ids):
            missing = sorted(set(ids) - set(result))
            raise LocalResearchStoreError(
                "view references unknown observations: " + ", ".join(missing)
            )
        invalid = sorted(
            str(row["observation_id"])
            for row in rows
            if row["status"] != "success"
        )
        if invalid:
            raise LocalResearchStoreError(
                "view references non-success observations: " + ", ".join(invalid)
            )
        return result

    def counts(self) -> dict[str, int]:
        with self._connect() as connection:
            return {
                table: int(
                    connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                )
                for table in (
                    "acquisition_rounds",
                    "acquisition_attempts",
                    "raw_objects",
                    "observations",
                    "facts",
                    "research_views",
                )
            }

    def verify(self) -> list[str]:
        errors: list[str] = []
        with self._connect() as connection:
            objects = connection.execute("SELECT * FROM raw_objects").fetchall()
            observations = connection.execute(
                "SELECT observation_id, status, raw_sha256 FROM observations"
            ).fetchall()
            rounds = connection.execute(
                "SELECT round_id, research_only, gate_unlock, production_allowed FROM acquisition_rounds"
            ).fetchall()
            views = connection.execute(
                "SELECT view_id, output_relative_path, output_sha256, "
                "input_observation_ids_json FROM research_views"
            ).fetchall()
            observation_statuses = {
                str(row["observation_id"]): str(row["status"])
                for row in connection.execute(
                    "SELECT observation_id, status FROM observations"
                ).fetchall()
            }
        known_objects = {str(row["object_sha256"]) for row in objects}
        for row in objects:
            try:
                path = self._store_path(row["relative_path"], kind="raw object")
            except LocalResearchStoreError as exc:
                errors.append(
                    f"invalid raw object path: {row['object_sha256']}: {exc}"
                )
                continue
            if not path.is_file():
                errors.append(f"missing raw object: {row['object_sha256']}")
                continue
            body = path.read_bytes()
            if len(body) != int(row["byte_length"]):
                errors.append(f"raw object length mismatch: {row['object_sha256']}")
            if sha256_bytes(body) != row["object_sha256"]:
                errors.append(f"raw object hash mismatch: {row['object_sha256']}")
        for row in observations:
            if row["status"] == "success" and not row["raw_sha256"]:
                errors.append(f"successful observation without raw object: {row['observation_id']}")
            elif (
                row["status"] == "success"
                and row["raw_sha256"] not in known_objects
            ):
                errors.append(
                    f"observation references unknown raw object: {row['observation_id']}"
                )
        for row in rounds:
            if not bool(row["research_only"]):
                errors.append(f"round is not research-only: {row['round_id']}")
            if bool(row["gate_unlock"]) or bool(row["production_allowed"]):
                errors.append(f"round has an unsafe permission flag: {row['round_id']}")
        for row in views:
            try:
                path = self._store_path(row["output_relative_path"], kind="view output")
            except LocalResearchStoreError as exc:
                errors.append(f"invalid research view path: {row['view_id']}: {exc}")
                continue
            if not path.is_file():
                errors.append(f"missing research view output: {row['view_id']}")
                continue
            if sha256_bytes(path.read_bytes()) != row["output_sha256"]:
                errors.append(f"research view output hash mismatch: {row['view_id']}")
            try:
                input_ids = json.loads(row["input_observation_ids_json"])
            except (TypeError, json.JSONDecodeError):
                errors.append(f"invalid research view dependencies: {row['view_id']}")
                continue
            if not isinstance(input_ids, list) or not input_ids:
                errors.append(f"research view has no dependencies: {row['view_id']}")
                continue
            unknown = sorted(
                str(value) for value in input_ids if str(value) not in observation_statuses
            )
            if unknown:
                errors.append(
                    f"research view references unknown observations: {row['view_id']}"
                )
            elif any(
                observation_statuses[str(value)] != "success" for value in input_ids
            ):
                errors.append(
                    f"research view references non-success observations: {row['view_id']}"
                )
        return errors


__all__ = [
    "DEFAULT_STORE_ROOT",
    "LocalResearchStore",
    "LocalResearchStoreConflictError",
    "LocalResearchStoreError",
    "SCHEMA_VERSION",
    "StoredObservation",
    "canonical_json",
    "sha256_bytes",
]
