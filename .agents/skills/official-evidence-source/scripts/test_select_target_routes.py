"""Tests for conservative target-route selection."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

import select_target_routes  # noqa: E402


class SelectTargetRoutesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.manifest = {
            "targets": [
                {"fund_code": "001668", "manager_key": "99fund"},
                {"fund_code": "004419", "manager_key": "99fund"},
            ],
            "routes": [
                {
                    "route_id": "99fund-homepage",
                    "scope": "manager_discovery",
                    "manager_key": "99fund",
                    "url": "https://www.99fund.com/",
                    "allowed_hosts": ["www.99fund.com"],
                }
            ],
        }

    def test_selects_same_origin_target_detail_and_resolves_relative_path(self) -> None:
        routes, rejected = select_target_routes.select_routes(
            self.manifest,
            {
                "candidates": [
                    {
                        "manager_key": "99fund",
                        "source_route_id": "99fund-homepage",
                        "candidate": "/main/products/pofund/001668/fundgk.shtml",
                        "candidate_kind": "attribute_url",
                        "source_body_sha256": "body-sha",
                    }
                ]
            },
            max_per_target=3,
        )
        self.assertEqual(len(routes), 1)
        self.assertEqual(routes[0]["fund_code"], "001668")
        self.assertEqual(routes[0]["url"], "https://www.99fund.com/main/products/pofund/001668/fundgk.shtml")
        self.assertEqual(routes[0]["source_discovery_body_sha256"], "body-sha")
        self.assertEqual(rejected, {})

    def test_rejects_trade_and_login_candidates(self) -> None:
        routes, rejected = select_target_routes.select_routes(
            self.manifest,
            {
                "candidates": [
                    {
                        "manager_key": "99fund",
                        "source_route_id": "99fund-homepage",
                        "candidate": "/trade/purchase-apply?fundId=001668",
                    },
                    {
                        "manager_key": "99fund",
                        "source_route_id": "99fund-homepage",
                        "candidate": "/login/001668",
                    },
                ]
            },
            max_per_target=3,
        )
        self.assertEqual(routes, [])
        self.assertEqual(rejected["trade_or_auth_route"], 2)

    def test_rejects_generic_or_unallowlisted_candidates(self) -> None:
        routes, rejected = select_target_routes.select_routes(
            self.manifest,
            {
                "candidates": [
                    {
                        "manager_key": "99fund",
                        "source_route_id": "99fund-homepage",
                        "candidate": "/fund/index.shtml",
                    },
                    {
                        "manager_key": "99fund",
                        "source_route_id": "99fund-homepage",
                        "candidate": "https://other.example/001668",
                    },
                ]
            },
            max_per_target=3,
        )
        self.assertEqual(routes, [])
        self.assertEqual(rejected["not_exactly_one_target_code"], 1)
        self.assertEqual(rejected["host_not_allowlisted"], 1)

    def test_rejects_frozen_url_and_missing_source_hash(self) -> None:
        manifest = {
            **self.manifest,
            "routes": [
                {
                    **self.manifest["routes"][0],
                },
                {
                    "route_id": "existing-detail",
                    "scope": "fund_detail_candidate",
                    "manager_key": "99fund",
                    "fund_code": "001668",
                    "url": "https://www.99fund.com/main/products/pofund/001668/fundgk.shtml",
                    "allowed_hosts": ["www.99fund.com"],
                },
            ],
        }
        routes, rejected = select_target_routes.select_routes(
            manifest,
            {
                "candidates": [
                    {
                        "manager_key": "99fund",
                        "source_route_id": "99fund-homepage",
                        "candidate": "/main/products/pofund/001668/fundgk.shtml",
                        "source_body_sha256": "body-sha",
                    },
                    {
                        "manager_key": "99fund",
                        "source_route_id": "99fund-homepage",
                        "candidate": "/main/products/pofund/004419/fundgk.shtml",
                    },
                ]
            },
            max_per_target=3,
        )
        self.assertEqual(routes, [])
        self.assertEqual(rejected["already_frozen_route"], 1)
        self.assertEqual(rejected["missing_source_body_hash"], 1)

    def test_fails_closed_when_one_target_has_too_many_candidates(self) -> None:
        candidates = [
            {
                "manager_key": "99fund",
                "source_route_id": "99fund-homepage",
                "candidate": f"/detail/001668?variant={index}",
                "source_body_sha256": "body-sha",
            }
            for index in range(1, 4)
        ]
        with self.assertRaisesRegex(ValueError, "001668=3"):
            select_target_routes.select_routes(self.manifest, {"candidates": candidates}, max_per_target=2)

    def test_expands_only_explicit_total_pages(self) -> None:
        manifest = {
            "targets": [{"fund_code": "001668"}],
            "routes": [{
                "route_id": "history-page-1",
                "manager_key": "99fund",
                "allowed_hosts": ["www.99fund.com"],
                "url": "https://www.99fund.com/history",
            }],
        }
        observation = {
            "route_id": "history-page-1",
            "fund_code": "001668",
            "status": "PASS",
            "request_url": "https://www.99fund.com/history?fundCode=001668&page=2",
            "body_sha256": "a" * 64,
            "pagination": {
                "total_pages": 3,
                "current_page": 2,
                "page_locator": "request_url_query=page=2",
                "total_pages_locator": "html_text=共 3 页",
            },
        }
        routes = select_target_routes.expand_pagination_routes(manifest, observation)
        self.assertEqual([route["page_number"] for route in routes], [1, 2, 3])
        self.assertEqual(
            [route["url"] for route in routes],
            [
                "https://www.99fund.com/history?fundCode=001668&page=1",
                "https://www.99fund.com/history?fundCode=001668&page=2",
                "https://www.99fund.com/history?fundCode=001668&page=3",
            ],
        )
        self.assertTrue(all(route["method"] == "GET" for route in routes))

    def test_pagination_requires_explicit_total_and_fixed_code(self) -> None:
        manifest = {
            "targets": [{"fund_code": "001668"}],
            "routes": [{
                "route_id": "history",
                "manager_key": "99fund",
                "allowed_hosts": ["www.99fund.com"],
                "url": "https://www.99fund.com/history",
            }],
        }
        base = {
            "route_id": "history",
            "fund_code": "001668",
            "status": "PASS",
            "request_url": "https://www.99fund.com/history?page=1",
            "body_sha256": "a" * 64,
        }
        with self.assertRaisesRegex(ValueError, "total_pages"):
            select_target_routes.expand_pagination_routes(manifest, base)
        with self.assertRaisesRegex(ValueError, "outside the frozen list"):
            select_target_routes.expand_pagination_routes(
                manifest,
                {**base, "fund_code": "999999", "pagination": {"total_pages": 2}},
            )


if __name__ == "__main__":
    unittest.main()
