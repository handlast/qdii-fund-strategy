#!/usr/bin/env python3
"""Stdlib unit tests for validate_packet.py."""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import validate_packet as vp  # noqa: E402


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _write(path: Path, data: bytes | str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8", newline="\n")
    else:
        path.write_bytes(data)


def build_minimal_packet(
    root: Path,
    *,
    codes: list[str] | None = None,
    omit_authorization: bool = False,
    drop_coverage_code: str | None = None,
    tamper_payload: bool = False,
    include_interface_artifacts: bool = False,
) -> Path:
    """Build a correctly sealed minimal discovery packet under root."""
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    (root / "downloads").mkdir()

    codes = codes or ["012922", "021842"]
    pilot = codes[:1]
    parent: list[str] = []
    frozen = codes[1:]

    sample_name = "sample.bin"
    sample_rel = f"downloads/{sample_name}"
    sample_bytes = b"official-sample-bytes\n"
    _write(root / sample_rel, sample_bytes)

    # coverage rows for all codes unless drop_coverage_code
    cov_codes = [c for c in codes if c != drop_coverage_code]
    cov_path = root / "coverage_matrix.csv"
    fieldnames = [
        "fund_code",
        "official_url",
        "official_artifact",
        "official_nav_fields",
        "official_adjusted_nav_terms",
        "aggregator_adjusted_nav",
        "adjusted_nav_status",
    ]
    with cov_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for code in cov_codes:
            w.writerow(
                {
                    "fund_code": code,
                    "official_url": f"https://example.invalid/fund/{code}",
                    "official_artifact": sample_rel,
                    "official_nav_fields": "单位净值;累计净值",
                    "official_adjusted_nav_terms": "none_observed",
                    "aggregator_adjusted_nav": "no",
                    "adjusted_nav_status": "NOT_FOUND_ON_REVIEWED_OFFICIAL_PUBLIC_PAGES",
                }
            )

    _write(root / "evidence_gap_log.md", "# gaps\n")
    _write(root / "source_candidates.md", "# candidates\n")

    if include_interface_artifacts:
        observation_lines = []
        index_targets = []
        for line_number, code in enumerate(codes, start=1):
            observation_lines.append(
                json.dumps(
                    {
                        "record_type": "response_summary",
                        "target_id": f"target-{code}",
                        "fund_code": code,
                        "interface_observation_status": "INTERFACE_NOT_OBSERVED",
                        "interface_observation_reasons": ["TARGET_ROW_NOT_PRESENT"],
                        "request_url": f"https://example.invalid/nav/{code}",
                        "http_status": 200,
                        "final_host": "example.invalid",
                        "retrieved_at_utc": "2026-07-17T00:00:00Z",
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                )
            )
            index_targets.append(
                {
                    "target_id": f"target-{code}",
                    "fund_code": code,
                    "interface_observation_status": "INTERFACE_NOT_OBSERVED",
                    "observation_count": 0,
                    "unique_date_count": 0,
                    "date_start": None,
                    "date_end": None,
                    "response_sha256": [],
                    "jsonl_line_start": line_number,
                    "jsonl_line_end": line_number,
                }
            )
        observation_bytes = ("\n".join(observation_lines) + "\n").encode("utf-8")
        _write(root / "interface_observations.jsonl", observation_bytes)
        observation_index = {
            "schema": "nav-source-harvester/interface-observation-index/1",
            "observation_file": "interface_observations.jsonl",
            "observation_file_sha256": _sha256_bytes(observation_bytes),
            "target_count": len(index_targets),
            "observation_count": 0,
            "unique_date_count": 0,
            "status_counts": {"INTERFACE_NOT_OBSERVED": len(index_targets)},
            "targets": index_targets,
        }
        _write(
            root / "interface_observation_index.json",
            json.dumps(observation_index, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        )

    payload_paths = [
        "coverage_matrix.csv",
        sample_rel,
        "evidence_gap_log.md",
        "source_candidates.md",
    ]
    if include_interface_artifacts:
        payload_paths.extend(
            ["interface_observations.jsonl", "interface_observation_index.json"]
        )
    # stable order
    payload_paths = sorted(set(payload_paths))

    payload_files = []
    for rel in payload_paths:
        p = root / rel
        b = p.read_bytes()
        payload_files.append(
            {"path": rel, "bytes": len(b), "sha256": _sha256_bytes(b)}
        )

    manifest: dict = {
        "packet_id": "unit_test_minimal",
        "generated_at": "2026-07-17T00:00:00+08:00",
        "temp_root": str(root),
        "work_scratch_root": str(root) + "_work",
        "authorization": {
            "date": "2026-07-17",
            "scope": "unit_test_only",
            "not_included": ["source_approval", "gate_unlock"],
        },
        "target_codes": {
            "pilot": pilot,
            "parent_reference": parent,
            "frozen_gaps": frozen,
        },
        "total_verdict": "NOT_READY",
        "verdict_qualifier": "unit-test minimal sealed packet",
        "field_discipline": {
            "unit_nav": "单位净值",
            "acc_nav": "累计净值",
            "adjusted_nav": "not observed in unit test",
        },
        "payload_files": payload_files,
        "control_files": ["MANIFEST.json", "sha256.txt"],
        "counts": {
            "payload_file_count": len(payload_files),
            "control_file_count": 2,
            "total_file_count": len(payload_files) + 2,
            "unmanifested_file_count": 0,
        },
        "hash_contract": {
            "manifest_lists": "payload_files only",
            "sha256_txt_lists": "payloads then MANIFEST.json",
            "sha256_txt_self_hash": False,
            "manifest_self_hash_in_payload": False,
        },
        "repo_writes": "none",
    }

    if omit_authorization:
        del manifest["authorization"]

    # If coverage was intentionally incomplete, still seal with current files.
    # Validator must FAIL on coverage/target mismatch even though hashes close.
    man_path = root / "MANIFEST.json"
    _write(man_path, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")

    lines = []
    for item in payload_files:
        lines.append(f"{item['sha256']}  {item['path']}")
    lines.append(f"{_sha256_file(man_path)}  MANIFEST.json")
    _write(root / "sha256.txt", "\n".join(lines) + "\n")

    if tamper_payload:
        # Tamper after seal so hashes diverge.
        with (root / "source_candidates.md").open("a", encoding="utf-8") as f:
            f.write("\n# TAMPER\n")

    return root


class ValidatePacketTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="adjnav_pkt_"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_minimal_packet_pass(self) -> None:
        root = build_minimal_packet(self.tmp / "ok")
        ok, summary = vp.validate_packet(root)
        self.assertTrue(ok, msg=summary.get("errors"))
        self.assertEqual(summary["payload_file_count"], 4)
        self.assertEqual(summary["control_file_count"], 2)
        self.assertEqual(summary["total_file_count"], 6)
        self.assertEqual(summary["unmanifested"], [])
        self.assertEqual(summary["mismatches"], [])

    def test_missing_authorization_fail(self) -> None:
        root = build_minimal_packet(self.tmp / "no_auth", omit_authorization=True)
        # Re-seal already done inside builder without authorization.
        ok, summary = vp.validate_packet(root)
        self.assertFalse(ok)
        joined = "\n".join(summary["errors"])
        self.assertIn("authorization", joined)

    def test_coverage_missing_target_code_even_if_resealed_fail(self) -> None:
        # Drop one target code from coverage, but recompute a correct seal.
        root = build_minimal_packet(
            self.tmp / "cov_miss",
            codes=["012922", "021842"],
            drop_coverage_code="021842",
        )
        ok, summary = vp.validate_packet(root)
        self.assertFalse(ok)
        joined = "\n".join(summary["errors"])
        self.assertIn("missing target codes", joined)
        self.assertIn("021842", joined)
        # Seal itself is closed.
        self.assertEqual(summary["mismatches"], [])
        self.assertEqual(summary["unmanifested"], [])

    def test_payload_tamper_fail(self) -> None:
        root = build_minimal_packet(self.tmp / "tamper", tamper_payload=True)
        ok, summary = vp.validate_packet(root)
        self.assertFalse(ok)
        self.assertGreaterEqual(len(summary["mismatches"]), 1)
        joined = "\n".join(summary["mismatches"] + summary["errors"])
        self.assertIn("source_candidates.md", joined)

    def test_optional_interface_observation_pair_is_sealed_and_validated(self) -> None:
        root = build_minimal_packet(
            self.tmp / "interface",
            include_interface_artifacts=True,
        )
        ok, summary = vp.validate_packet(root)
        self.assertTrue(ok, msg=summary.get("errors"))
        self.assertEqual(summary["interface_observation_artifacts"]["target_count"], 2)
        self.assertEqual(summary["interface_observation_artifacts"]["observation_count"], 0)

    def test_interface_observation_row_contract_rejects_invalid_nav_value(self) -> None:
        root = build_minimal_packet(
            self.tmp / "interface_invalid",
            include_interface_artifacts=True,
        )
        path = root / "interface_observations.jsonl"
        path.write_text(
            json.dumps(
                {
                    "record_type": "observation",
                    "target_id": "target-012922",
                    "fund_code": "012922",
                    "fund_code_match": True,
                    "date": "2026-07-17",
                    "date_match": True,
                    "nav_field": "unit_nav",
                    "raw_field_name": "DWJZ",
                    "field_position": "$.data[0].DWJZ",
                    "raw_value": "0",
                    "request_url": "https://example.invalid/nav",
                    "request_params": {},
                    "http_status": 200,
                    "final_host": "example.invalid",
                    "retrieved_at_utc": "2026-07-17T00:00:00Z",
                    "response_sha256": "a" * 64,
                    "observation_status": "INTERFACE_EXPLICIT_OBSERVED",
                }
            )
            + "\n",
            encoding="utf-8",
        )
        # This intentionally changes the sealed payload; the validator must
        # still report the semantic failure in addition to the hash mismatch.
        ok, summary = vp.validate_packet(root)
        self.assertFalse(ok)
        joined = "\n".join(summary["errors"])
        self.assertIn("NAV value must be finite and positive", joined)


if __name__ == "__main__":
    unittest.main()
