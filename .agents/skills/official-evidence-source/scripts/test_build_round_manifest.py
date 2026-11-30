"""Focused tests for the no-browser route policy in manifest freezing."""

from __future__ import annotations

import sys
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_round_manifest  # noqa: E402


class BuildRoundManifestTests(unittest.TestCase):
    def test_main_emits_no_browser_manifest_policy(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            base = Path(temp_dir)
            cohort_path = base / "cohort.json"
            names_path = base / "fund_names.json"
            round_root = base / "round"
            codes = [f"{index:06d}" for index in range(1, 51)]
            cohort_path.write_text(json.dumps({"selected_codes": codes}), encoding="utf-8")
            names_path.write_text(
                json.dumps({code: f"华夏测试基金{code}A(QDII)" for code in codes}, ensure_ascii=False),
                encoding="utf-8",
            )
            argv = [
                "build_round_manifest.py",
                "--cohort", str(cohort_path),
                "--fund-names", str(names_path),
                "--round-root", str(round_root),
                "--repo", str(base),
            ]
            with patch.object(sys, "argv", argv):
                self.assertEqual(build_round_manifest.main(), 0)

            manifest = json.loads((round_root / "source_round_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["transport_policy"]["mode"], "NO_BROWSER_GET_ONLY")
            self.assertEqual(manifest["browser"]["status"], "BROWSER_BLOCKED")
            self.assertEqual(manifest["browser"]["recovery_attempts"], 0)
            self.assertTrue(all(route["method"] == "GET" for route in manifest["routes"]))
            self.assertTrue(all(route["network_eligible"] for route in manifest["routes"]))

    def test_normalizes_network_route_to_no_session_get(self) -> None:
        normalized = build_round_manifest.prepare_route({
            "route_id": "homepage",
            "scope": "manager_discovery",
            "url": "https://official.example/",
            "allowed_hosts": ["official.example"],
        })
        self.assertEqual(normalized["method"], "GET")
        self.assertTrue(normalized["network_eligible"])
        self.assertEqual(normalized["fetch_policy"], "GET_NO_SESSION")

    def test_preserves_dynamic_endpoint_as_record_only(self) -> None:
        normalized = build_round_manifest.prepare_route({
            "route_id": "dynamic",
            "scope": "official_dynamic_endpoint_definition",
            "method": "POST",
            "url": "https://official.example/api/nav",
            "allowed_hosts": ["official.example"],
        })
        self.assertEqual(normalized["method"], "POST")
        self.assertFalse(normalized["network_eligible"])
        self.assertEqual(normalized["fetch_policy"], "record_only")

    def test_rejects_interactive_metadata_on_network_route(self) -> None:
        with self.assertRaisesRegex(ValueError, "only GET routes"):
            build_round_manifest.prepare_route({
                "route_id": "post",
                "scope": "official_api_candidate",
                "method": "POST",
                "url": "https://official.example/api/nav",
                "allowed_hosts": ["official.example"],
            })
        with self.assertRaisesRegex(ValueError, "session/form"):
            build_round_manifest.prepare_route({
                "route_id": "login",
                "scope": "official_api_candidate",
                "method": "GET",
                "requires_login": True,
                "url": "https://official.example/api/nav",
                "allowed_hosts": ["official.example"],
            })
        with self.assertRaisesRegex(ValueError, "request/session"):
            build_round_manifest.prepare_route({
                "route_id": "dynamic-secret",
                "scope": "official_dynamic_endpoint_definition",
                "method": "POST",
                "credentials": {"token": "must-not-be-frozen"},
                "url": "https://official.example/api/nav",
                "allowed_hosts": ["official.example"],
            })


if __name__ == "__main__":
    unittest.main()
