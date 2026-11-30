"""Focused tests for immutable observation reuse."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError


sys.path.insert(0, str(Path(__file__).parent))

import fetch_official_routes  # noqa: E402


def route(route_id: str, url: str) -> dict[str, object]:
    return {
        "route_id": route_id,
        "scope": "manager_discovery",
        "manager_key": "example",
        "fund_code": None,
        "url": url,
        "allowed_hosts": ["official.example"],
    }


def write_round(
    root: Path,
    routes: list[dict[str, object]],
    observations: list[dict[str, object]],
) -> None:
    manifest = {
        "schema_version": 1,
        "targets": [],
        "routes": routes,
        "network_budget": {"timeout_seconds": 1, "retries": 0},
    }
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
    root.mkdir(parents=True)
    (root / "source_round_manifest.json").write_bytes(manifest_bytes)
    observation_dir = root / "observations"
    observation_dir.mkdir()
    (observation_dir / "index.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
                "observations": observations,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def pass_observation(route_id: str, body_path: str, body: bytes) -> dict[str, object]:
    return {
        "route_id": route_id,
        "status": "PASS",
        "retrieved_at": "2026-08-04T00:00:00+00:00",
        "body_path": body_path,
        "body_sha256": hashlib.sha256(body).hexdigest(),
        "body_bytes": len(body),
    }


class FetchOfficialRoutesTests(unittest.TestCase):
    def test_get_policy_defaults_do_not_break_prior_round_reuse_identity(self) -> None:
        legacy = route("example-homepage", "https://official.example/")
        current = {
            **legacy,
            "method": "GET",
            "network_eligible": True,
            "fetch_policy": "GET_NO_SESSION",
        }
        self.assertEqual(
            fetch_official_routes.canonical_route(legacy),
            fetch_official_routes.canonical_route(current),
        )

    def test_does_not_retry_http_error(self) -> None:
        route_value = route("not-found", "https://official.example/missing")
        http_error = HTTPError(
            route_value["url"],
            404,
            "not found",
            hdrs=None,
            fp=None,
        )
        opener = type("Opener", (), {"open": lambda self, request, timeout: (_ for _ in ()).throw(http_error)})()
        with patch.object(fetch_official_routes, "build_opener", return_value=opener) as opener_mock:
            observation = fetch_official_routes.fetch(route_value, timeout=1, retries=3)
        self.assertEqual(observation["status"], "HTTP_ERROR")
        opener_mock.assert_called_once()

    def test_records_dynamic_endpoint_without_network_call(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "round"
            dynamic_route = {
                **route("dynamic-002400", "https://official.example/api/nav"),
                "scope": "official_dynamic_endpoint_definition",
                "fund_code": "002400",
                "method": "POST",
                "network_eligible": False,
                "fetch_policy": "record_only",
            }
            write_round(root, [dynamic_route], [])

            with patch.object(fetch_official_routes, "fetch") as fetch_mock:
                sys.argv = [
                    "fetch_official_routes.py",
                    "--manifest",
                    str(root / "source_round_manifest.json"),
                ]
                self.assertEqual(fetch_official_routes.main(), 0)

            fetch_mock.assert_not_called()
            index = json.loads((root / "observations" / "index.json").read_text(encoding="utf-8"))
            observation = index["observations"][0]
            self.assertEqual(observation["status"], "DYNAMIC_ENDPOINT_NOT_CALLED")
            self.assertFalse(observation["network_attempted"])
            self.assertEqual(observation["method"], "POST")
            self.assertEqual(index["summary"]["network_route_count"], 0)
            self.assertEqual(index["summary"]["policy_blocked_route_count"], 1)

    def test_records_login_required_get_without_network_call(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "round"
            login_route = {
                **route("login-002400", "https://official.example/nav"),
                "fund_code": "002400",
                "requires_login": True,
            }
            write_round(root, [login_route], [])

            with patch.object(fetch_official_routes, "fetch") as fetch_mock:
                sys.argv = [
                    "fetch_official_routes.py",
                    "--manifest",
                    str(root / "source_round_manifest.json"),
                ]
                self.assertEqual(fetch_official_routes.main(), 0)

            fetch_mock.assert_not_called()
            index = json.loads((root / "observations" / "index.json").read_text(encoding="utf-8"))
            observation = index["observations"][0]
            self.assertEqual(observation["status"], "CREDENTIAL_REQUIRED")
            self.assertFalse(observation["network_attempted"])
            self.assertEqual(index["summary"]["network_route_count"], 0)

    def test_reuses_revalidated_success_without_network(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            base = Path(temp_dir)
            prior = base / "prior"
            current = base / "current"
            selected_route = route("example-homepage", "https://official.example/")
            body = b"frozen body"
            write_round(
                prior,
                [selected_route],
                [pass_observation("example-homepage", "observations/bodies/example.body", body)],
            )
            (prior / "observations" / "bodies").mkdir()
            (prior / "observations" / "bodies" / "example.body").write_bytes(body)
            write_round(current, [selected_route], [])

            with patch.object(fetch_official_routes, "fetch") as fetch_mock:
                sys.argv = [
                    "fetch_official_routes.py",
                    "--manifest",
                    str(current / "source_round_manifest.json"),
                    "--reuse-from",
                    str(prior),
                ]
                self.assertEqual(fetch_official_routes.main(), 0)

            fetch_mock.assert_not_called()
            index = json.loads((current / "observations" / "index.json").read_text(encoding="utf-8"))
            observation = index["observations"][0]
            self.assertEqual(index["summary"]["reused_route_count"], 1)
            self.assertEqual(index["summary"]["network_route_count"], 0)
            self.assertEqual(observation["retrieved_at"], "2026-08-04T00:00:00+00:00")
            self.assertEqual((current / observation["body_path"]).read_bytes(), body)
            self.assertEqual(observation["reuse_provenance"]["source_body_path"], "observations/bodies/example.body")

    def test_rejects_tampered_body_and_fetches_that_route(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            base = Path(temp_dir)
            prior = base / "prior"
            current = base / "current"
            selected_route = route("example-homepage", "https://official.example/")
            original_body = b"original body"
            write_round(
                prior,
                [selected_route],
                [pass_observation("example-homepage", "observations/bodies/example.body", original_body)],
            )
            (prior / "observations" / "bodies").mkdir()
            (prior / "observations" / "bodies" / "example.body").write_bytes(b"tampered body")
            write_round(current, [selected_route], [])

            def network_fetch(route_value: dict[str, object], timeout: float, retries: int):
                return (
                    {
                        "route_id": route_value["route_id"],
                        "status": "PASS",
                        "retrieved_at": "2026-08-04T01:00:00+00:00",
                    },
                    b"network body",
                )

            with patch.object(fetch_official_routes, "fetch", side_effect=network_fetch) as fetch_mock:
                sys.argv = [
                    "fetch_official_routes.py",
                    "--manifest",
                    str(current / "source_round_manifest.json"),
                    "--reuse-from",
                    str(prior),
                ]
                self.assertEqual(fetch_official_routes.main(), 0)

            fetch_mock.assert_called_once()
            index = json.loads((current / "observations" / "index.json").read_text(encoding="utf-8"))
            observation = index["observations"][0]
            self.assertEqual(index["summary"]["reused_route_count"], 0)
            self.assertEqual(index["summary"]["network_route_count"], 1)
            self.assertNotIn("reuse_provenance", observation)
            self.assertEqual((current / observation["body_path"]).read_bytes(), b"network body")

    def test_reuses_failure_and_fetches_new_route(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            base = Path(temp_dir)
            prior = base / "prior"
            current = base / "current"
            failed_route = route("example-homepage", "https://official.example/")
            new_route = route("example-detail", "https://official.example/detail")
            failed_observation = {
                "route_id": "example-homepage",
                "status": "TRANSPORT_ERROR",
                "retrieved_at": "2026-08-04T00:00:00+00:00",
                "error": "TimeoutError: prior timeout",
            }
            write_round(prior, [failed_route], [failed_observation])
            write_round(current, [failed_route, new_route], [])

            def network_fetch(route_value: dict[str, object], timeout: float, retries: int):
                return (
                    {
                        "route_id": route_value["route_id"],
                        "status": "PASS",
                        "retrieved_at": "2026-08-04T01:00:00+00:00",
                    },
                    b"new body",
                )

            with patch.object(fetch_official_routes, "fetch", side_effect=network_fetch) as fetch_mock:
                sys.argv = [
                    "fetch_official_routes.py",
                    "--manifest",
                    str(current / "source_round_manifest.json"),
                    "--reuse-from",
                    str(prior),
                ]
                self.assertEqual(fetch_official_routes.main(), 0)

            self.assertEqual([call.args[0]["route_id"] for call in fetch_mock.call_args_list], ["example-detail"])
            index = json.loads((current / "observations" / "index.json").read_text(encoding="utf-8"))
            self.assertEqual(index["summary"]["reused_route_count"], 1)
            self.assertEqual(index["summary"]["network_route_count"], 1)
            self.assertEqual(index["summary"]["reused_failure_count"], 1)
            self.assertEqual(index["observations"][0]["status"], "TRANSPORT_ERROR")
            self.assertEqual(index["observations"][0]["retrieved_at"], "2026-08-04T00:00:00+00:00")


if __name__ == "__main__":
    unittest.main()
