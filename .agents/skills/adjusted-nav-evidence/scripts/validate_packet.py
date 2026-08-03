#!/usr/bin/env python3
"""Deterministic sealed-packet validator for adjusted-nav-evidence packages.

Stdlib only. Exit 0 on success, non-zero on any contract failure.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any

ROOT_ALLOWLIST = frozenset(
    {
        "downloads",
        "coverage_matrix.csv",
        "evidence_gap_log.md",
        "source_candidates.md",
        # Optional interface-observation payloads.  They are still required
        # to be declared and sealed when present.
        "interface_observations.jsonl",
        "interface_observation_index.json",
        "observations.jsonl",
        "observation_index.json",
        "MANIFEST.json",
        "sha256.txt",
    }
)

OPTIONAL_INTERFACE_ARTIFACT_PAIRS = (
    ("interface_observations.jsonl", "interface_observation_index.json"),
    ("observations.jsonl", "observation_index.json"),
)

CONTROL_NAMES = ("MANIFEST.json", "sha256.txt")
REPORT_PAYLOAD_NAMES = (
    "coverage_matrix.csv",
    "evidence_gap_log.md",
    "source_candidates.md",
)

DISCOVERY_VERDICTS = frozenset(
    {
        "CANDIDATE_PACKET_ASSEMBLED",
        "CREDENTIAL_OR_LICENSE_REQUIRED",
        "DISCOVERY_EXHAUSTED_NOT_READY",
        "NOT_READY",
    }
)

REQUIRED_MANIFEST_TOP = (
    "packet_id",
    "generated_at",
    "temp_root",
    "work_scratch_root",
    "authorization",
    "target_codes",
    "total_verdict",
    "verdict_qualifier",
    "field_discipline",
    "payload_files",
    "control_files",
    "counts",
    "hash_contract",
    "repo_writes",
)

REQUIRED_COUNTS = (
    "payload_file_count",
    "control_file_count",
    "total_file_count",
    "unmanifested_file_count",
)

REQUIRED_AUTH = ("date", "scope", "not_included")
REQUIRED_TARGET_LISTS = ("pilot", "parent_reference", "frozen_gaps")
REQUIRED_FIELD_DISCIPLINE = ("unit_nav", "acc_nav", "adjusted_nav")
REQUIRED_HASH_CONTRACT = (
    "manifest_lists",
    "sha256_txt_lists",
    "sha256_txt_self_hash",
    "manifest_self_hash_in_payload",
)

REQUIRED_PAYLOAD_ITEM = ("path", "bytes", "sha256")

REQUIRED_COVERAGE_COLUMNS = (
    "fund_code",
    "official_url",
    "official_artifact",
    "official_nav_fields",
    "official_adjusted_nav_terms",
    "aggregator_adjusted_nav",
    "adjusted_nav_status",
)

OPTIONAL_COVERAGE_COLUMNS = (
    "interface_observation_status",
    "interface_observed_research_only",
    "interface_observation_count",
    "interface_unique_date_count",
    "interface_date_start",
    "interface_date_end",
    "interface_response_sha256",
    "interface_provenance_path",
)

INTERFACE_OBSERVATION_STATUSES = frozenset(
    {"INTERFACE_EXPLICIT_OBSERVED", "INTERFACE_NOT_OBSERVED", "UNKNOWN"}
)
INTERFACE_NAV_FIELDS = frozenset({"unit_nav", "acc_nav", "adjusted_nav"})

# Critical coverage fields that must be non-empty strings.
CRITICAL_COVERAGE_NONEMPTY = (
    "fund_code",
    "official_url",
    "official_nav_fields",
    "official_adjusted_nav_terms",
    "aggregator_adjusted_nav",
    "adjusted_nav_status",
)

AGGREGATOR_ADJUSTED_ALLOWED = frozenset({"yes", "no", "UNKNOWN"})

SHA256_HEX_LEN = 64
SHA_LINE_RE_SPLIT = "  "  # two spaces
DRIVE_PATH_RE = re.compile(r"^[A-Za-z]:")


class Findings:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def err(self, msg: str) -> None:
        self.errors.append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    @property
    def ok(self) -> bool:
        return not self.errors


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def rel_posix(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def list_all_files(root: Path) -> list[str]:
    files: list[str] = []
    for p in sorted(root.rglob("*")):
        if p.is_file():
            files.append(rel_posix(p, root))
    return files


def is_nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and value.strip() != ""


def validate_rel_path(rel: str, *, where: str, findings: Findings) -> bool:
    """Reject absolute, drive, backslash, empty, and . / .. segment paths."""
    if not isinstance(rel, str) or rel.strip() == "" or rel != rel.strip():
        findings.err(f"{where}: invalid path {rel!r}")
        return False
    if "\\" in rel:
        findings.err(f"{where}: backslash not allowed in path {rel!r}")
        return False
    if rel.startswith("/") or rel.startswith("~"):
        findings.err(f"{where}: absolute path not allowed: {rel!r}")
        return False
    if DRIVE_PATH_RE.match(rel):
        findings.err(f"{where}: drive-letter path not allowed: {rel!r}")
        return False
    parts = rel.split("/")
    if any(p == "" for p in parts):
        findings.err(f"{where}: empty path segment not allowed: {rel!r}")
        return False
    if any(p in {".", ".."} for p in parts):
        findings.err(f"{where}: '.' or '..' segments not allowed: {rel!r}")
        return False
    return True


def parse_sha256_txt(path: Path, findings: Findings) -> list[tuple[str, str]]:
    """Return ordered list of (hex, relpath)."""
    text = path.read_text(encoding="utf-8")
    if text and not text.endswith("\n"):
        findings.err("sha256.txt must end with a trailing newline")
    lines = text.splitlines()
    entries: list[tuple[str, str]] = []
    for i, line in enumerate(lines, start=1):
        if line.strip() == "":
            findings.err(f"sha256.txt line {i}: empty line not allowed")
            continue
        if SHA_LINE_RE_SPLIT not in line:
            findings.err(
                f"sha256.txt line {i}: expected '<hex>{SHA_LINE_RE_SPLIT}<path>' "
                f"(two spaces), got: {line!r}"
            )
            continue
        digest, rel = line.split(SHA_LINE_RE_SPLIT, 1)
        if len(digest) != SHA256_HEX_LEN or any(c not in "0123456789abcdef" for c in digest):
            findings.err(f"sha256.txt line {i}: invalid sha256 hex: {digest!r}")
            continue
        if not validate_rel_path(rel, where=f"sha256.txt line {i}", findings=findings):
            continue
        if rel == "sha256.txt":
            findings.err("sha256.txt must not hash itself")
            continue
        entries.append((digest, rel))
    return entries


def validate_root_allowlist(root: Path, findings: Findings) -> None:
    names = {p.name for p in root.iterdir()}
    extra = sorted(names - ROOT_ALLOWLIST)
    missing_ctrl = [n for n in CONTROL_NAMES if n not in names]
    if extra:
        findings.err(f"root allowlist violated; unexpected entries: {extra}")
    for n in missing_ctrl:
        findings.err(f"missing required control file at package root: {n}")
    if "downloads" not in names:
        findings.err("missing required directory: downloads/")
    for n in REPORT_PAYLOAD_NAMES:
        if n not in names:
            findings.err(f"missing required report file: {n}")


def _require_str_field(
    obj: dict[str, Any], key: str, where: str, findings: Findings
) -> None:
    if key not in obj:
        findings.err(f"{where} missing field: {key}")
        return
    if not is_nonempty_str(obj[key]):
        findings.err(f"{where}.{key} must be a non-empty string")


def validate_manifest_schema(manifest: dict[str, Any], findings: Findings) -> None:
    for key in REQUIRED_MANIFEST_TOP:
        if key not in manifest:
            findings.err(f"MANIFEST.json missing required top-level field: {key}")

    for key in (
        "packet_id",
        "generated_at",
        "temp_root",
        "work_scratch_root",
        "verdict_qualifier",
        "repo_writes",
    ):
        if key in manifest and not is_nonempty_str(manifest[key]):
            findings.err(f"MANIFEST.json.{key} must be a non-empty string")

    # total_verdict
    verdict = manifest.get("total_verdict")
    if not is_nonempty_str(verdict):
        findings.err("MANIFEST.json.total_verdict must be a non-empty string")
    elif verdict not in DISCOVERY_VERDICTS:
        findings.err(
            f"MANIFEST.json.total_verdict={verdict!r} not in discovery set "
            f"{sorted(DISCOVERY_VERDICTS)}"
        )

    # authorization
    auth = manifest.get("authorization")
    if not isinstance(auth, dict):
        findings.err("MANIFEST.json.authorization must be an object")
    else:
        for key in REQUIRED_AUTH:
            if key not in auth:
                findings.err(f"MANIFEST.json.authorization missing field: {key}")
        for key in ("date", "scope"):
            if key in auth and not is_nonempty_str(auth[key]):
                findings.err(f"MANIFEST.json.authorization.{key} must be non-empty string")
        ni = auth.get("not_included")
        if "not_included" in auth:
            if not isinstance(ni, list) or not ni:
                findings.err(
                    "MANIFEST.json.authorization.not_included must be a non-empty list"
                )
            else:
                for i, item in enumerate(ni):
                    if not is_nonempty_str(item):
                        findings.err(
                            f"MANIFEST.json.authorization.not_included[{i}] "
                            "must be non-empty string"
                        )

    # target_codes
    targets = manifest.get("target_codes")
    all_codes: list[str] = []
    if not isinstance(targets, dict):
        findings.err("MANIFEST.json.target_codes must be an object")
    else:
        for key in REQUIRED_TARGET_LISTS:
            if key not in targets:
                findings.err(f"MANIFEST.json.target_codes missing field: {key}")
                continue
            val = targets[key]
            if not isinstance(val, list):
                findings.err(f"MANIFEST.json.target_codes.{key} must be a list")
                continue
            if key == "pilot" and len(val) == 0:
                findings.err("MANIFEST.json.target_codes.pilot must be non-empty")
            for i, code in enumerate(val):
                if not is_nonempty_str(code):
                    findings.err(
                        f"MANIFEST.json.target_codes.{key}[{i}] must be non-empty string"
                    )
                else:
                    all_codes.append(code.strip())
        if all_codes and len(all_codes) != len(set(all_codes)):
            seen: set[str] = set()
            dups: set[str] = set()
            for c in all_codes:
                if c in seen:
                    dups.add(c)
                seen.add(c)
            findings.err(
                f"MANIFEST.json.target_codes has duplicate fund codes: {sorted(dups)}"
            )

    # field_discipline
    fd = manifest.get("field_discipline")
    if not isinstance(fd, dict):
        findings.err("MANIFEST.json.field_discipline must be an object")
    else:
        for key in REQUIRED_FIELD_DISCIPLINE:
            if key not in fd:
                findings.err(f"MANIFEST.json.field_discipline missing field: {key}")
            elif not is_nonempty_str(fd[key]):
                findings.err(
                    f"MANIFEST.json.field_discipline.{key} must be non-empty string"
                )

    # hash_contract
    hc = manifest.get("hash_contract")
    if not isinstance(hc, dict):
        findings.err("MANIFEST.json.hash_contract must be an object")
    else:
        for key in REQUIRED_HASH_CONTRACT:
            if key not in hc:
                findings.err(f"MANIFEST.json.hash_contract missing field: {key}")
        for key in ("manifest_lists", "sha256_txt_lists"):
            if key in hc and not is_nonempty_str(hc[key]):
                findings.err(
                    f"MANIFEST.json.hash_contract.{key} must be non-empty string"
                )
        for key in ("sha256_txt_self_hash", "manifest_self_hash_in_payload"):
            if key in hc and not isinstance(hc[key], bool):
                findings.err(
                    f"MANIFEST.json.hash_contract.{key} must be boolean"
                )
            elif key in hc and hc[key] is not False:
                findings.err(
                    f"MANIFEST.json.hash_contract.{key} must be false"
                )

    # counts
    counts = manifest.get("counts")
    if not isinstance(counts, dict):
        findings.err("MANIFEST.json.counts must be an object")
    else:
        for key in REQUIRED_COUNTS:
            if key not in counts:
                findings.err(f"MANIFEST.json.counts missing field: {key}")
            elif not isinstance(counts[key], int) or isinstance(counts[key], bool):
                findings.err(f"MANIFEST.json.counts.{key} must be int")

    # payload_files
    payload = manifest.get("payload_files")
    if not isinstance(payload, list):
        findings.err("MANIFEST.json.payload_files must be a list")
        payload = []
    if len(payload) == 0:
        findings.err("MANIFEST.json.payload_files must be non-empty")
    for i, item in enumerate(payload):
        if not isinstance(item, dict):
            findings.err(f"payload_files[{i}] must be object")
            continue
        for k in REQUIRED_PAYLOAD_ITEM:
            if k not in item:
                findings.err(f"payload_files[{i}] missing {k}")
        if "path" in item:
            p = item["path"]
            if validate_rel_path(p, where=f"payload_files[{i}].path", findings=findings):
                if p in CONTROL_NAMES:
                    findings.err(f"payload_files must not include control file: {p}")
        if "bytes" in item and (
            not isinstance(item["bytes"], int)
            or isinstance(item["bytes"], bool)
            or item["bytes"] < 0
        ):
            findings.err(f"payload_files[{i}].bytes must be non-negative int")
        if "sha256" in item:
            d = item["sha256"]
            if not isinstance(d, str) or len(d) != SHA256_HEX_LEN or any(
                c not in "0123456789abcdef" for c in d
            ):
                findings.err(f"payload_files[{i}].sha256 invalid")

    # control_files
    control = manifest.get("control_files")
    if not isinstance(control, list):
        findings.err("MANIFEST.json.control_files must be a list")
    else:
        if set(control) != set(CONTROL_NAMES):
            findings.err(
                f"control_files must be exactly {list(CONTROL_NAMES)}, got {control}"
            )
        if len(control) != len(set(control)):
            findings.err("control_files contains duplicates")


def expected_target_code_set(manifest: dict[str, Any]) -> set[str] | None:
    targets = manifest.get("target_codes")
    if not isinstance(targets, dict):
        return None
    codes: set[str] = set()
    for key in REQUIRED_TARGET_LISTS:
        val = targets.get(key)
        if not isinstance(val, list):
            return None
        for code in val:
            if is_nonempty_str(code):
                codes.add(code.strip())
    return codes


def validate_coverage_matrix(
    path: Path,
    findings: Findings,
    *,
    expected_codes: set[str] | None,
    payload_set: set[str],
) -> dict[str, Any]:
    info: dict[str, Any] = {"rows": 0, "codes": []}
    if not path.is_file():
        findings.err("coverage_matrix.csv missing")
        return info

    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames or []
        missing_cols = [c for c in REQUIRED_COVERAGE_COLUMNS if c not in fieldnames]
        if missing_cols:
            findings.err(
                f"coverage_matrix.csv missing required columns: {missing_cols}"
            )

        codes: list[str] = []
        for i, row in enumerate(reader, start=2):
            code = (row.get("fund_code") or "").strip()
            if not code:
                findings.err(f"coverage_matrix.csv line {i}: empty fund_code")
                continue
            codes.append(code)

            for col in CRITICAL_COVERAGE_NONEMPTY:
                val = row.get(col)
                if val is None or str(val).strip() == "":
                    findings.err(
                        f"coverage_matrix.csv line {i}: critical field {col} is empty"
                    )

            adj = (row.get("aggregator_adjusted_nav") or "").strip()
            if adj and adj not in AGGREGATOR_ADJUSTED_ALLOWED:
                findings.err(
                    f"coverage_matrix.csv line {i}: aggregator_adjusted_nav="
                    f"{adj!r} not in {sorted(AGGREGATOR_ADJUSTED_ALLOWED)}"
                )

            artifact = (row.get("official_artifact") or "").strip()
            if artifact:
                if not validate_rel_path(
                    artifact,
                    where=f"coverage_matrix.csv line {i} official_artifact",
                    findings=findings,
                ):
                    pass
                elif not artifact.startswith("downloads/"):
                    findings.err(
                        f"coverage_matrix.csv line {i}: official_artifact must be "
                        f"under downloads/, got {artifact!r}"
                    )
                elif artifact not in payload_set:
                    findings.err(
                        f"coverage_matrix.csv line {i}: official_artifact {artifact!r} "
                        "is not a declared payload file"
                    )

            if "interface_observation_status" in fieldnames:
                interface_status = (
                    row.get("interface_observation_status") or ""
                ).strip().upper()
                if interface_status and interface_status not in INTERFACE_OBSERVATION_STATUSES:
                    findings.err(
                        f"coverage_matrix.csv line {i}: invalid "
                        f"interface_observation_status={interface_status!r}"
                    )
                observed = (
                    row.get("interface_observed_research_only") or ""
                ).strip().lower()
                if observed and observed not in {"true", "false"}:
                    findings.err(
                        f"coverage_matrix.csv line {i}: "
                        "interface_observed_research_only must be true or false"
                    )
                for count_column in (
                    "interface_observation_count",
                    "interface_unique_date_count",
                ):
                    count_value = (row.get(count_column) or "").strip()
                    if count_value:
                        try:
                            parsed_count = int(count_value)
                        except ValueError:
                            parsed_count = -1
                        if parsed_count < 0:
                            findings.err(
                                f"coverage_matrix.csv line {i}: {count_column} "
                                "must be a non-negative integer"
                            )
                if (
                    "interface_observation_count" in fieldnames
                    and "interface_unique_date_count" in fieldnames
                ):
                    obs_text = (row.get("interface_observation_count") or "").strip()
                    unique_text = (row.get("interface_unique_date_count") or "").strip()
                    if obs_text and unique_text:
                        try:
                            if int(unique_text) > int(obs_text):
                                findings.err(
                                    f"coverage_matrix.csv line {i}: unique interface "
                                    "dates exceed observation count"
                                )
                        except ValueError:
                            pass
                for date_column in ("interface_date_start", "interface_date_end"):
                    date_value = (row.get(date_column) or "").strip()
                    if date_value and not _valid_interface_date(date_value):
                        findings.err(
                            f"coverage_matrix.csv line {i}: {date_column} must be an ISO date"
                        )
                hash_value = row.get("interface_response_sha256")
                if hash_value and _interface_hashes(hash_value) is None:
                    findings.err(
                        f"coverage_matrix.csv line {i}: interface_response_sha256 has invalid hash"
                    )
                provenance_path = (
                    row.get("interface_provenance_path") or ""
                ).strip()
                if provenance_path:
                    if validate_rel_path(
                        provenance_path,
                        where=f"coverage_matrix.csv line {i} interface_provenance_path",
                        findings=findings,
                    ) and provenance_path not in payload_set:
                        findings.err(
                            f"coverage_matrix.csv line {i}: interface_provenance_path "
                            f"{provenance_path!r} is not a declared payload file"
                        )

        info["rows"] = len(codes)
        info["codes"] = codes
        if len(codes) != len(set(codes)):
            seen: set[str] = set()
            dups: set[str] = set()
            for c in codes:
                if c in seen:
                    dups.add(c)
                seen.add(c)
            findings.err(f"coverage_matrix.csv fund_code not unique: {sorted(dups)}")

        if expected_codes is not None:
            actual = set(codes)
            missing = sorted(expected_codes - actual)
            extra = sorted(actual - expected_codes)
            if missing:
                findings.err(
                    "coverage_matrix.csv fund_code set missing target codes: "
                    f"{missing}"
                )
            if extra:
                findings.err(
                    "coverage_matrix.csv fund_code set has extra codes not in "
                    f"target_codes: {extra}"
                )

    return info


def _valid_interface_date(value: object) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    try:
        date.fromisoformat(text[:10])
    except ValueError:
        return False
    return True


def _valid_interface_utc(value: object) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


def _valid_interface_hash(value: object) -> bool:
    text = str(value or "").strip().lower()
    return len(text) == SHA256_HEX_LEN and all(
        char in "0123456789abcdef" for char in text
    )


def _interface_hashes(value: object) -> list[str] | None:
    if value is None or str(value).strip() == "":
        return []
    raw_values: object = value
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("["):
            try:
                raw_values = json.loads(text)
            except json.JSONDecodeError:
                return None
        else:
            raw_values = [item.strip() for item in text.replace(",", ";").split(";")]
    if not isinstance(raw_values, list):
        return None
    hashes = [str(item).strip().lower() for item in raw_values if str(item).strip()]
    return hashes if all(_valid_interface_hash(item) for item in hashes) else None


def _validate_interface_observation_line(
    item: dict[str, Any], *, where: str, findings: Findings
) -> str:
    status = str(
        item.get("observation_status")
        or item.get("interface_observation_status")
        or ""
    ).strip().upper()
    if status not in INTERFACE_OBSERVATION_STATUSES:
        findings.err(f"{where}: invalid interface observation status {status!r}")
        status = "UNKNOWN"

    target_code = str(
        item.get("fund_code") or item.get("target_fund_code") or ""
    ).strip()
    if not target_code:
        findings.err(f"{where}: missing fund_code/target_fund_code")

    record_type = str(item.get("record_type") or "").strip()
    is_observation = record_type == "observation" or status == "INTERFACE_EXPLICIT_OBSERVED"
    if not is_observation:
        response_hash = item.get("response_sha256") or item.get("raw_response_sha256")
        if response_hash not in (None, "") and not _valid_interface_hash(response_hash):
            findings.err(f"{where}: invalid response_sha256")
        return status

    if status != "INTERFACE_EXPLICIT_OBSERVED":
        findings.err(f"{where}: row observation must be explicitly observed")
    if item.get("fund_code_match") is not True:
        findings.err(f"{where}: fund_code_match must be true")
    if item.get("date_match") is not True:
        findings.err(f"{where}: date_match must be true")
    if not _valid_interface_date(item.get("date")):
        findings.err(f"{where}: date must be an ISO date")
    if str(item.get("nav_field") or "").strip() not in INTERFACE_NAV_FIELDS:
        findings.err(f"{where}: nav_field must be a canonical NAV field")

    raw_value = item.get("raw_value") if "raw_value" in item else item.get("value")
    try:
        numeric_value = float(raw_value)
    except (TypeError, ValueError):
        numeric_value = float("nan")
    if not math.isfinite(numeric_value) or numeric_value <= 0:
        findings.err(f"{where}: NAV value must be finite and positive")

    response_hash = item.get("response_sha256") or item.get("raw_response_sha256")
    if not _valid_interface_hash(response_hash):
        findings.err(f"{where}: response_sha256 is required and must be valid")
    request_url = str(
        item.get("request_url") or item.get("requested_url") or item.get("url") or ""
    ).strip()
    if not request_url.startswith(("http://", "https://")):
        findings.err(f"{where}: request_url must be an absolute HTTP(S) URL")
    if not str(item.get("final_host") or "").strip():
        findings.err(f"{where}: final_host is required")
    try:
        status_code = int(item.get("http_status"))
    except (TypeError, ValueError):
        status_code = 0
    if not 200 <= status_code < 300:
        findings.err(f"{where}: http_status must be successful")
    if not _valid_interface_utc(
        item.get("retrieved_at_utc")
        or item.get("observed_at_utc")
        or item.get("retrieved_at")
    ):
        findings.err(f"{where}: retrieved_at_utc must include a timezone")
    if not str(item.get("raw_field_name") or item.get("field_name") or "").strip():
        findings.err(f"{where}: raw_field_name is required")
    if not str(
        item.get("field_position")
        or item.get("field_locus")
        or item.get("json_path")
        or ""
    ).strip():
        findings.err(f"{where}: field_position is required")
    if not (
        str(item.get("request_params_fingerprint") or "").strip()
        or "request_params" in item
        or "params" in item
    ):
        findings.err(f"{where}: request parameters or fingerprint are required")
    fingerprint = item.get("request_params_fingerprint")
    if fingerprint not in (None, "") and not _valid_interface_hash(fingerprint):
        findings.err(f"{where}: request_params_fingerprint is invalid")
    return status


def validate_interface_observation_artifacts(
    root: Path,
    findings: Findings,
    *,
    payload_set: set[str],
) -> dict[str, Any]:
    """Validate optional observation JSONL/index files without changing old packets."""

    info: dict[str, Any] = {
        "pairs": [],
        "target_count": 0,
        "observation_count": 0,
        "unique_date_count": 0,
    }
    for jsonl_name, index_name in OPTIONAL_INTERFACE_ARTIFACT_PAIRS:
        jsonl_path = root / jsonl_name
        index_path = root / index_name
        if not jsonl_path.exists() and not index_path.exists():
            continue
        pair_label = f"{jsonl_name}/{index_name}"
        info["pairs"].append(pair_label)
        if not jsonl_path.is_file() or not index_path.is_file():
            findings.err(f"interface observation pair incomplete: {pair_label}")
            continue
        if jsonl_name not in payload_set or index_name not in payload_set:
            findings.err(f"interface observation pair must be declared in payload_files: {pair_label}")

        jsonl_rows: list[dict[str, Any]] = []
        try:
            text = jsonl_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            findings.err(f"{jsonl_name} cannot be read: {exc}")
            continue
        if not text.endswith("\n"):
            findings.err(f"{jsonl_name} must end with a trailing newline")
        for line_number, line in enumerate(text.splitlines(), start=1):
            if not line.strip():
                findings.err(f"{jsonl_name} line {line_number}: empty line not allowed")
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError as exc:
                findings.err(f"{jsonl_name} line {line_number}: invalid JSON: {exc}")
                continue
            if not isinstance(item, dict):
                findings.err(f"{jsonl_name} line {line_number}: row must be an object")
                continue
            _validate_interface_observation_line(
                item, where=f"{jsonl_name} line {line_number}", findings=findings
            )
            jsonl_rows.append(item)

        try:
            index = json.loads(index_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            findings.err(f"{index_name} cannot be read as JSON: {exc}")
            continue
        if not isinstance(index, dict):
            findings.err(f"{index_name} root must be an object")
            continue
        targets = index.get("targets")
        if not isinstance(targets, list):
            targets = index.get("records")
        if not isinstance(targets, list):
            findings.err(f"{index_name} must contain a targets list")
            continue
        declared_jsonl_hash = index.get("observation_file_sha256") or index.get("jsonl_sha256")
        if declared_jsonl_hash is not None:
            actual_jsonl_hash = sha256_file(jsonl_path)
            if declared_jsonl_hash != actual_jsonl_hash:
                findings.err(f"{index_name}: observation JSONL SHA-256 mismatch")

        seen_target_ids: set[str] = set()
        total_observations = 0
        total_unique_dates = 0
        for target_index, target in enumerate(targets):
            where = f"{index_name}.targets[{target_index}]"
            if not isinstance(target, dict):
                findings.err(f"{where} must be an object")
                continue
            target_id = str(target.get("target_id") or "").strip()
            if not target_id:
                findings.err(f"{where}.target_id is required")
                continue
            if target_id in seen_target_ids:
                findings.err(f"{index_name}: duplicate target_id {target_id!r}")
            seen_target_ids.add(target_id)
            status = str(target.get("interface_observation_status") or "").strip().upper()
            if status not in INTERFACE_OBSERVATION_STATUSES:
                findings.err(f"{where}: invalid interface observation status {status!r}")
            try:
                observation_count = int(target.get("observation_count"))
                unique_date_count = int(target.get("unique_date_count"))
            except (TypeError, ValueError):
                observation_count = unique_date_count = -1
                findings.err(f"{where}: observation counts must be integers")
            if observation_count < 0 or unique_date_count < 0:
                findings.err(f"{where}: observation counts must be non-negative")
            if unique_date_count > observation_count:
                findings.err(f"{where}: unique_date_count exceeds observation_count")
            try:
                line_start = int(target.get("jsonl_line_start"))
                line_end = int(target.get("jsonl_line_end"))
            except (TypeError, ValueError):
                line_start = line_end = 0
                findings.err(f"{where}: JSONL line range must be integers")
            if not 1 <= line_start <= line_end <= len(jsonl_rows):
                findings.err(f"{where}: JSONL line range is outside the observation file")
                segment: list[dict[str, Any]] = []
            else:
                segment = jsonl_rows[line_start - 1 : line_end]
            target_segments = [
                item for item in segment if str(item.get("target_id") or "").strip() == target_id
            ]
            if len(target_segments) != len(segment):
                findings.err(f"{where}: JSONL line range contains another target")
            explicit_segments = [
                item
                for item in target_segments
                if str(
                    item.get("observation_status")
                    or item.get("interface_observation_status")
                    or ""
                ).strip().upper()
                == "INTERFACE_EXPLICIT_OBSERVED"
            ]
            if len(explicit_segments) != observation_count:
                findings.err(
                    f"{where}: observation_count does not match JSONL explicit rows"
                )
            unique_dates = {
                str(item.get("date") or "").strip()
                for item in explicit_segments
                if str(item.get("date") or "").strip()
            }
            if len(unique_dates) != unique_date_count:
                findings.err(f"{where}: unique_date_count does not match JSONL rows")
            if status == "INTERFACE_EXPLICIT_OBSERVED" and observation_count == 0:
                findings.err(f"{where}: explicit status requires at least one observation")
            if status != "INTERFACE_EXPLICIT_OBSERVED" and observation_count:
                findings.err(f"{where}: non-explicit status cannot contain observations")
            total_observations += max(observation_count, 0)
            total_unique_dates += max(unique_date_count, 0)

        if index.get("target_count") is not None and index.get("target_count") != len(targets):
            findings.err(f"{index_name}: target_count does not match targets")
        if index.get("observation_count") is not None and index.get("observation_count") != total_observations:
            findings.err(f"{index_name}: observation_count does not match targets")
        if index.get("unique_date_count") is not None and index.get("unique_date_count") != total_unique_dates:
            findings.err(f"{index_name}: unique_date_count does not match targets")
        info["target_count"] += len(targets)
        info["observation_count"] += total_observations
        info["unique_date_count"] += total_unique_dates

    return info


def validate_packet(root: Path) -> tuple[bool, dict[str, Any]]:
    findings = Findings()
    summary: dict[str, Any] = {
        "package_root": str(root),
        "payload_file_count": 0,
        "control_file_count": 0,
        "total_file_count": 0,
        "unmanifested": [],
        "missing": [],
        "mismatches": [],
        "manifest_sha256": None,
        "coverage_codes": [],
        "errors": [],
        "warnings": [],
    }

    if not root.is_dir():
        findings.err(f"package root is not a directory: {root}")
        summary["errors"] = findings.errors
        return False, summary

    validate_root_allowlist(root, findings)

    manifest_path = root / "MANIFEST.json"
    sha_path = root / "sha256.txt"
    if not manifest_path.is_file() or not sha_path.is_file():
        summary["errors"] = findings.errors
        summary["warnings"] = findings.warnings
        return False, summary

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        findings.err(f"MANIFEST.json is not valid JSON: {exc}")
        summary["errors"] = findings.errors
        return False, summary
    if not isinstance(manifest, dict):
        findings.err("MANIFEST.json root must be an object")
        summary["errors"] = findings.errors
        return False, summary

    validate_manifest_schema(manifest, findings)

    payload_items = (
        manifest.get("payload_files")
        if isinstance(manifest.get("payload_files"), list)
        else []
    )
    control_files = (
        manifest.get("control_files")
        if isinstance(manifest.get("control_files"), list)
        else list(CONTROL_NAMES)
    )

    payload_paths: list[str] = []
    for item in payload_items:
        if isinstance(item, dict) and isinstance(item.get("path"), str):
            payload_paths.append(item["path"])

    payload_set = set(payload_paths)
    control_set = set(c for c in control_files if isinstance(c, str))

    overlap = sorted(payload_set & control_set)
    if overlap:
        findings.err(f"payload/control intersection not empty: {overlap}")

    if len(payload_paths) != len(payload_set):
        findings.err("payload_files paths are not unique")

    actual = set(list_all_files(root))
    declared = payload_set | control_set
    unmanifested = sorted(actual - declared)
    missing = sorted(declared - actual)
    summary["unmanifested"] = unmanifested
    summary["missing"] = missing
    if unmanifested:
        findings.err(f"unmanifested files present: {unmanifested}")
    if missing:
        findings.err(f"declared files missing on disk: {missing}")

    mismatches: list[str] = []
    for item in payload_items:
        if not isinstance(item, dict):
            continue
        rel = item.get("path")
        if not isinstance(rel, str):
            continue
        fp = root / rel
        if not fp.is_file():
            continue
        actual_bytes = fp.stat().st_size
        actual_hash = sha256_file(fp)
        if item.get("bytes") != actual_bytes:
            mismatches.append(
                f"{rel}: bytes manifest={item.get('bytes')} actual={actual_bytes}"
            )
        if item.get("sha256") != actual_hash:
            mismatches.append(f"{rel}: sha256 mismatch vs MANIFEST.payload_files")

    sha_entries = parse_sha256_txt(sha_path, findings)
    sha_paths = [p for _, p in sha_entries]
    if sha_paths and sha_paths[-1] != "MANIFEST.json":
        findings.err("sha256.txt last entry must be MANIFEST.json")
    payload_from_sha = (
        sha_paths[:-1] if sha_paths and sha_paths[-1] == "MANIFEST.json" else sha_paths
    )

    if len(sha_paths) != len(set(sha_paths)):
        findings.err("sha256.txt paths are not unique")

    if payload_from_sha != payload_paths:
        findings.err(
            "sha256.txt payload order must exactly match MANIFEST.payload_files order"
        )

    sha_set = set(sha_paths)
    expected_sha_set = payload_set | {"MANIFEST.json"}
    if sha_set != expected_sha_set:
        only_sha = sorted(sha_set - expected_sha_set)
        only_exp = sorted(expected_sha_set - sha_set)
        if only_sha:
            findings.err(f"sha256.txt has unexpected paths: {only_sha}")
        if only_exp:
            findings.err(f"sha256.txt missing paths: {only_exp}")

    for digest, rel in sha_entries:
        fp = root / rel
        if not fp.is_file():
            continue
        actual_hash = sha256_file(fp)
        if actual_hash != digest:
            mismatches.append(f"{rel}: sha256 mismatch vs sha256.txt")
        if rel != "MANIFEST.json":
            man_item = next(
                (
                    x
                    for x in payload_items
                    if isinstance(x, dict) and x.get("path") == rel
                ),
                None,
            )
            if man_item and man_item.get("sha256") != digest:
                mismatches.append(
                    f"{rel}: sha256.txt digest != MANIFEST.payload_files digest"
                )

    manifest_hash = sha256_file(manifest_path)
    summary["manifest_sha256"] = manifest_hash
    man_lines = [d for d, p in sha_entries if p == "MANIFEST.json"]
    if len(man_lines) != 1:
        findings.err("sha256.txt must contain exactly one MANIFEST.json entry")
    elif man_lines[0] != manifest_hash:
        mismatches.append("MANIFEST.json: external hash in sha256.txt is stale/wrong")

    if "sha256.txt" in sha_set:
        findings.err("sha256.txt must not include a self-hash entry")

    summary["mismatches"] = mismatches
    if mismatches:
        for m in mismatches:
            findings.err(m)

    payload_count = len(payload_set)
    control_count = len(control_set)
    if not unmanifested and not missing:
        total_count = len(actual)
    else:
        total_count = len(declared)
    summary["payload_file_count"] = payload_count
    summary["control_file_count"] = control_count
    summary["total_file_count"] = total_count

    counts = manifest.get("counts") if isinstance(manifest.get("counts"), dict) else {}
    if counts.get("payload_file_count") != payload_count:
        findings.err(
            f"counts.payload_file_count={counts.get('payload_file_count')} "
            f"!= actual {payload_count}"
        )
    if counts.get("control_file_count") != control_count:
        findings.err(
            f"counts.control_file_count={counts.get('control_file_count')} "
            f"!= actual {control_count}"
        )
    if counts.get("total_file_count") != payload_count + control_count:
        findings.err(
            f"counts.total_file_count={counts.get('total_file_count')} "
            f"!= payload+control {payload_count + control_count}"
        )
    if counts.get("unmanifested_file_count") != len(unmanifested):
        findings.err(
            f"counts.unmanifested_file_count={counts.get('unmanifested_file_count')} "
            f"!= actual {len(unmanifested)}"
        )

    expected_codes = expected_target_code_set(manifest)
    cov = validate_coverage_matrix(
        root / "coverage_matrix.csv",
        findings,
        expected_codes=expected_codes,
        payload_set=payload_set,
    )
    summary["coverage_codes"] = cov.get("codes", [])
    interface_artifacts = validate_interface_observation_artifacts(
        root,
        findings,
        payload_set=payload_set,
    )
    summary["interface_observation_artifacts"] = interface_artifacts

    summary["errors"] = findings.errors
    summary["warnings"] = findings.warnings
    return findings.ok, summary


def print_report(ok: bool, summary: dict[str, Any]) -> None:
    status = "PASS" if ok else "FAIL"
    print(f"status={status}")
    print(f"package_root={summary.get('package_root')}")
    print(f"payload_file_count={summary.get('payload_file_count')}")
    print(f"control_file_count={summary.get('control_file_count')}")
    print(f"total_file_count={summary.get('total_file_count')}")
    print(f"unmanifested_count={len(summary.get('unmanifested') or [])}")
    print(f"missing_count={len(summary.get('missing') or [])}")
    print(f"mismatch_count={len(summary.get('mismatches') or [])}")
    print(f"manifest_sha256={summary.get('manifest_sha256')}")
    if summary.get("unmanifested"):
        print("unmanifested=" + ",".join(summary["unmanifested"]))
    else:
        print("unmanifested=")
    if summary.get("missing"):
        print("missing=" + ",".join(summary["missing"]))
    else:
        print("missing=")
    if summary.get("mismatches"):
        print("mismatches:")
        for m in summary["mismatches"]:
            print(f"  - {m}")
    else:
        print("mismatches=")
    if summary.get("errors"):
        print("errors:")
        for e in summary["errors"]:
            print(f"  - {e}")
    if summary.get("warnings"):
        print("warnings:")
        for w in summary["warnings"]:
            print(f"  - {w}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate an adjusted-nav sealed discovery packet root"
    )
    parser.add_argument(
        "package_root",
        type=str,
        help="Path to sealed package root (contains downloads/, MANIFEST.json, sha256.txt)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Also emit a final JSON object to stdout after the text report",
    )
    args = parser.parse_args(argv)
    root = Path(args.package_root).expanduser().resolve()
    ok, summary = validate_packet(root)
    print_report(ok, summary)
    if args.json:
        print("---json---")
        print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
