#!/usr/bin/env python3
"""Focused regression tests for the bounded NAV source fetcher."""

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

import batch_fetch  # noqa: E402


class BatchFetchTests(unittest.TestCase):
    def _manifest_path(self, targets: list[dict[str, Any]]) -> Path:
        temp = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
        path = Path(temp.name)
        temp.close()
        path.write_text(
            json.dumps({"run_id": "test", "max_targets": 50, "targets": targets}),
            encoding="utf-8",
        )
        self.addCleanup(path.unlink, missing_ok=True)
        return path

    def test_ordered_url_candidates_are_normalized_and_bounded(self) -> None:
        path = self._manifest_path([
            {
                "target_id": "t1",
                "fund_code": "000001",
                "source_kind": "manager_official",
                "source_id": "manager.example.detail",
                "url": "https://example.invalid/first",
                "url_candidates": [
                    "https://example.invalid/first",
                    "https://example.invalid/second",
                ],
                "allowed_hosts": ["example.invalid"],
            }
        ])
        _, targets, _ = batch_fetch._load_manifest(path, 50)
        self.assertEqual(
            targets[0]["url_candidates"],
            ["https://example.invalid/first", "https://example.invalid/second"],
        )

        too_many = [f"https://example.invalid/{index}" for index in range(9)]
        too_many_path = self._manifest_path([
            {
                "target_id": "t2",
                "fund_code": "000002",
                "source_kind": "manager_official",
                "source_id": "manager.example.detail",
                "url": too_many[0],
                "url_candidates": too_many,
            }
        ])
        with self.assertRaisesRegex(ValueError, "at most"):
            batch_fetch._load_manifest(too_many_path, 50)

    def test_fetch_uses_first_body_bearing_candidate_and_keeps_attempt_trail(self) -> None:
        target = {
            "target_id": "t1",
            "fund_code": "000001",
            "source_kind": "manager_official",
            "source_id": "manager.example.detail",
            "url": "https://example.invalid/first",
            "url_candidates": [
                "https://example.invalid/first",
                "https://example.invalid/second",
            ],
            "allowed_hosts": ["example.invalid"],
        }
        calls: list[str] = []

        def fake_fetch_once(candidate: dict[str, Any], timeout: float, user_agent: str):
            del timeout, user_agent
            calls.append(candidate["url"])
            if candidate["url"].endswith("/first"):
                return {
                    "http_status": 404,
                    "final_url": candidate["url"],
                    "final_host": "example.invalid",
                    "content_type": "text/html",
                    "host_check": "PASS",
                    "outcome": "HTTP_ERROR",
                }, b"not found", False
            return {
                "http_status": 200,
                "final_url": candidate["url"],
                "final_host": "example.invalid",
                "content_type": "application/json",
                "host_check": "PASS",
                "outcome": "FETCHED_HOST_VERIFIED",
            }, b"selected", False

        original = batch_fetch._fetch_once
        batch_fetch._fetch_once = fake_fetch_once
        self.addCleanup(setattr, batch_fetch, "_fetch_once", original)

        result, body = batch_fetch._fetch_target(
            target, retries=0, timeout=1.0, retry_delay=0.0, user_agent="test"
        )
        self.assertEqual(calls, target["url_candidates"])
        self.assertEqual(result["selected_candidate_index"], 1)
        self.assertEqual(result["selected_url"], target["url_candidates"][1])
        self.assertEqual(body, b"selected")
        self.assertEqual(len(result["candidate_attempts"]), 2)
        self.assertEqual(result["candidate_attempts"][0]["http_status"], 404)
        self.assertEqual(result["candidate_attempts"][1]["outcome"], "FETCHED_HOST_VERIFIED")

    def test_failed_candidate_bodies_are_not_returned_for_retention(self) -> None:
        target = {
            "target_id": "t-fail",
            "fund_code": "000004",
            "source_kind": "manager_official",
            "source_id": "manager.example.detail",
            "url": "https://example.invalid/first",
            "url_candidates": [
                "https://example.invalid/first",
                "https://example.invalid/second",
            ],
            "allowed_hosts": ["example.invalid"],
        }

        def fake_fetch_once(candidate: dict[str, Any], timeout: float, user_agent: str):
            del timeout, user_agent
            return {
                "http_status": 404,
                "final_url": candidate["url"],
                "final_host": "example.invalid",
                "content_type": "text/html",
                "host_check": "PASS",
                "outcome": "HTTP_ERROR",
            }, b"error page", False

        original = batch_fetch._fetch_once
        batch_fetch._fetch_once = fake_fetch_once
        self.addCleanup(setattr, batch_fetch, "_fetch_once", original)

        result, body = batch_fetch._fetch_target(
            target, retries=0, timeout=1.0, retry_delay=0.0, user_agent="test"
        )
        self.assertIsNone(body)
        self.assertIsNone(result["selected_url"])
        self.assertEqual(result["candidate_attempts"][-1]["outcome"], "HTTP_ERROR")

    def test_candidates_must_stay_on_declared_allowed_hosts(self) -> None:
        path = self._manifest_path([
            {
                "target_id": "t-host",
                "fund_code": "000005",
                "source_kind": "manager_official",
                "source_id": "manager.example.detail",
                "url": "https://example.invalid/detail",
                "url_candidates": [
                    "https://example.invalid/detail",
                    "https://other.invalid/detail",
                ],
                "allowed_hosts": ["example.invalid"],
            }
        ])
        with self.assertRaisesRegex(ValueError, "outside allowed_hosts"):
            batch_fetch._load_manifest(path, 50)

    def test_stable_attempt_projection_ignores_retry_count(self) -> None:
        base = {
            "candidate_index": 0,
            "requested_url": "https://example.invalid/detail",
            "final_url": "https://example.invalid/detail",
            "final_host": "example.invalid",
            "http_status": 200,
            "host_check": "PASS",
            "outcome": "FETCHED_HOST_VERIFIED",
            "body_route_reason": None,
        }
        one_retry = {**base, "attempt_count": 1}
        three_retries = {**base, "attempt_count": 3}
        first = batch_fetch._stable_candidate_attempts({"candidate_attempts": [one_retry]})
        second = batch_fetch._stable_candidate_attempts({"candidate_attempts": [three_retries]})
        self.assertEqual(first, second)

    def test_scorecard_keeps_transport_and_parser_boundaries_separate(self) -> None:
        records = [
            {
                "outcome": "FETCHED_HOST_VERIFIED",
                "http_status": 200,
                "source_id": "official.example",
                "selected_candidate_index": 1,
                "body_sha256": "a",
                "candidate_attempts": [
                    {"outcome": "BODY_ROUTE_REJECTED", "http_status": 200, "host_check": "PASS", "attempt_count": 1},
                    {"outcome": "FETCHED_HOST_VERIFIED", "http_status": 200, "host_check": "PASS", "attempt_count": 1},
                ],
            },
            {
                "outcome": "HTTP_ERROR",
                "http_status": 404,
                "source_id": "official.example",
                "selected_candidate_index": None,
                "body_sha256": None,
                "candidate_attempts": [
                    {"outcome": "HTTP_ERROR", "http_status": 404, "host_check": "PASS", "attempt_count": 1},
                ],
            },
        ]
        scorecard = batch_fetch._scorecard(records, dry_run=False, unique_response_count=1)
        self.assertEqual(scorecard["success_target_count"], 1)
        self.assertEqual(scorecard["failure_target_count"], 1)
        self.assertEqual(scorecard["http_200_body_route_rejection_count"], 1)
        self.assertEqual(scorecard["candidate_fallback_target_count"], 1)
        self.assertEqual(scorecard["unique_response_count"], 1)
        self.assertEqual(scorecard["field_semantics_status"], "NOT_PARSED_BY_TRANSPORT_HELPER")

    def test_http_200_generic_error_body_does_not_stop_candidate_fallback(self) -> None:
        target = {
            "target_id": "t3",
            "fund_code": "000003",
            "source_kind": "manager_official",
            "source_id": "manager.example.detail",
            "url": "https://example.invalid/error-shell",
            "url_candidates": [
                "https://example.invalid/error-shell",
                "https://example.invalid/detail",
            ],
            "allowed_hosts": ["example.invalid"],
            "body_reject_markers": ["example home shell"],
        }

        def fake_fetch_once(candidate: dict[str, Any], timeout: float, user_agent: str):
            del timeout, user_agent
            body = b"<title>example home shell</title>" if candidate["url"].endswith("shell") else b"fund detail"
            return {
                "http_status": 200,
                "final_url": candidate["url"],
                "final_host": "example.invalid",
                "content_type": "text/html",
                "host_check": "PASS",
                "outcome": "FETCHED_HOST_VERIFIED",
            }, body, False

        original = batch_fetch._fetch_once
        batch_fetch._fetch_once = fake_fetch_once
        self.addCleanup(setattr, batch_fetch, "_fetch_once", original)

        result, body = batch_fetch._fetch_target(
            target, retries=0, timeout=1.0, retry_delay=0.0, user_agent="test"
        )
        self.assertEqual(result["selected_candidate_index"], 1)
        self.assertEqual(body, b"fund detail")
        self.assertEqual(result["candidate_attempts"][0]["outcome"], "BODY_ROUTE_REJECTED")
        self.assertEqual(result["candidate_attempts"][0]["body_route_reason"], "example home shell")


if __name__ == "__main__":
    unittest.main()
