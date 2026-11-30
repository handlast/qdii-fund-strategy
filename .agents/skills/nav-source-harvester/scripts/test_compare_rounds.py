#!/usr/bin/env python3
"""Regression tests for the offline bounded-round comparator."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import compare_rounds  # noqa: E402


def _record(target_id: str, outcome: str, **extra: Any) -> dict[str, Any]:
    success = outcome in compare_rounds.SUCCESS_OUTCOMES
    record: dict[str, Any] = {
        "target_id": target_id,
        "fund_code": target_id[:6],
        "source_kind": "manager_official",
        "source_id": "manager.example",
        "candidate_url_count": 1,
        "selected_candidate_index": 0 if success else None,
        "selected_url": "https://example.invalid/fund" if success else None,
        "final_url": "https://example.invalid/fund" if success else None,
        "final_host": "example.invalid" if success else None,
        "http_status": 200 if success else None,
        "content_type": "text/html" if success else "",
        "host_check": "PASS" if success else "UNKNOWN",
        "outcome": outcome,
        "body_route_reason": None,
        "body_bytes": 8 if success else 0,
        "body_sha256": "body-hash" if success else None,
        "duplicate_of": None,
        "candidate_attempts": [],
        "retrieved_at_utc": "2026-08-02T00:00:00Z",
    }
    record.update(extra)
    return record


def _write_run(root: Path, records: list[dict[str, Any]], *, run_id: str = "run") -> None:
    root.mkdir()
    manifest = {
        "schema": compare_rounds.SCHEMA,
        "run_id": run_id,
        "input_manifest_sha256": f"input-{run_id}",
        "stable_evidence_sha256": f"stable-{run_id}",
        "target_count": len(records),
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
        "repo_writes": [],
        "scorecard": {
            "success_target_count": sum(
                item["outcome"] in compare_rounds.SUCCESS_OUTCOMES for item in records
            ),
            "failure_target_count": sum(
                item["outcome"] not in compare_rounds.SUCCESS_OUTCOMES for item in records
            ),
            "http_status_counts": {},
        },
        "status": "PARTIAL_HARVEST_REPAIR_PENDING",
    }
    (root / "run_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (root / "fetch_records.json").write_text(json.dumps(records), encoding="utf-8")


class CompareRoundsTests(unittest.TestCase):
    def test_improvement_and_regression_are_explicit(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp) / "base"
            current = Path(temp) / "current"
            _write_run(
                base,
                [
                    _record("000001:fund", "HTTP_ERROR", http_status=404),
                    _record("000002:fund", "FETCHED_HOST_VERIFIED"),
                ],
                run_id="base",
            )
            _write_run(
                current,
                [
                    _record("000001:fund", "FETCHED_HOST_VERIFIED"),
                    _record("000002:fund", "HTTP_ERROR", http_status=503),
                ],
                run_id="current",
            )
            result = compare_rounds.compare_runs(
                compare_rounds.load_run(base), compare_rounds.load_run(current)
            )
        self.assertEqual(result["comparison_status"], "REGRESSION_OBSERVED")
        self.assertEqual(result["transition_counts"], {"IMPROVED": 1, "REGRESSED": 1})
        action_codes = {item["action_code"] for item in result["next_round_actions"]}
        self.assertIn("PARSE_IDENTITY_AND_FIELD_SEMANTICS", action_codes)
        self.assertIn("BOUNDED_RETRY_OR_DEFER", action_codes)
        self.assertFalse(result["controls"]["gate_unlock"])

    def test_retrieval_time_and_retry_count_do_not_change_comparison(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp) / "base"
            current = Path(temp) / "current"
            base_record = _record(
                "000001:fund",
                "BODY_ROUTE_REJECTED",
                retrieved_at_utc="2026-08-02T00:00:00Z",
                candidate_attempts=[
                    {
                        "candidate_index": 0,
                        "requested_url": "https://example.invalid/fund",
                        "final_url": "https://example.invalid/fund",
                        "final_host": "example.invalid",
                        "http_status": 200,
                        "host_check": "PASS",
                        "outcome": "BODY_ROUTE_REJECTED",
                        "body_route_reason": "challenge",
                        "attempt_count": 1,
                    }
                ],
            )
            current_record = json.loads(json.dumps(base_record))
            current_record["retrieved_at_utc"] = "2026-08-02T01:00:00Z"
            current_record["candidate_attempts"][0]["attempt_count"] = 3
            _write_run(base, [base_record], run_id="same")
            _write_run(current, [current_record], run_id="same")
            result = compare_rounds.compare_runs(
                compare_rounds.load_run(base), compare_rounds.load_run(current)
            )
        self.assertEqual(result["comparison_status"], "NO_TRANSPORT_IMPROVEMENT")
        self.assertEqual(result["transition_counts"], {"UNCHANGED_FAILURE": 1})
        self.assertEqual(result["current_failure_class_counts"], {"BODY_ROUTE_REJECTED": 1})

    def test_first_round_still_emits_bounded_actions(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            current = Path(temp) / "current"
            _write_run(
                current,
                [_record("000001:fund", "NOT_FETCHED_DRY_RUN")],
                run_id="first",
            )
            result = compare_rounds.compare_runs(None, compare_rounds.load_run(current))
        self.assertEqual(result["comparison_status"], "BASELINE_NOT_PROVIDED")
        self.assertEqual(result["next_round_actions"][0]["action_code"], "RUN_BOUNDED_FETCH")
        self.assertEqual(result["field_semantics_status"], "NOT_PARSED_BY_COMPARATOR")

    def test_legacy_run_without_scorecard_remains_target_comparable(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            current = Path(temp) / "legacy"
            _write_run(
                current,
                [_record("000001:fund", "FETCHED_HOST_VERIFIED")],
                run_id="legacy",
            )
            manifest_path = current / "run_manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest.pop("scorecard")
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            result = compare_rounds.compare_runs(None, compare_rounds.load_run(current))
        self.assertEqual(result["current"]["scorecard_status"], "LEGACY_SCORECARD_NOT_DECLARED")
        self.assertEqual(result["scorecard_delta"], {"scalar": {}, "counters": {}})

    def test_parser_diagnostic_counters_are_compared_without_admission(self) -> None:
        delta = compare_rounds._scorecard_delta(
            {
                "interface_response_hash_status_counts": {"VERIFIED": 1},
                "interface_observation_nav_field_counts": {"unit_nav": 2},
            },
            {
                "interface_response_hash_status_counts": {
                    "VERIFIED": 1,
                    "MISMATCH": 1,
                },
                "interface_observation_nav_field_counts": {
                    "unit_nav": 2,
                    "acc_nav": 2,
                },
            },
        )
        self.assertEqual(
            delta["counters"]["interface_response_hash_status_counts"],
            {"MISMATCH": 1, "VERIFIED": 0},
        )
        self.assertEqual(
            delta["counters"]["interface_observation_nav_field_counts"],
            {"acc_nav": 2, "unit_nav": 0},
        )

    def test_enabled_research_control_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            current = Path(temp) / "current"
            _write_run(
                current,
                [_record("000001:fund", "FETCHED_HOST_VERIFIED")],
                run_id="unsafe",
            )
            manifest_path = current / "run_manifest.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["optimization_allowed"] = True
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "optimization_allowed"):
                compare_rounds.load_run(current)


if __name__ == "__main__":
    unittest.main()
