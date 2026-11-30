"""Read-only validation and coverage report for the approved profile table."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Mapping

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.backtest.fund_profile import (  # noqa: E402
    PROFILE_APPROVED,
    PROFILE_CANDIDATE,
    PROFILE_REJECTED,
    PROFILE_TABLE,
    FundProfileRegistry,
    ProfileValidationError,
    normalize_code,
)


def load_universe(path: Path | str) -> dict[str, str]:
    csv_path = Path(path)
    if not csv_path.exists():
        return {}
    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        return {
            normalize_code(row.get("code", "")): str(row.get("name") or row.get("pool") or "")
            for row in csv.DictReader(handle)
        }


def profile_validation_report(
    registry: FundProfileRegistry,
    universe: Mapping[object, object] | None = None,
    *,
    as_of: object | None = None,
) -> dict[str, object]:
    """Return a deterministic, non-mutating profile and coverage report."""
    status_counts = {
        status: sum(profile.status == status for profile in registry.profiles)
        for status in (PROFILE_APPROVED, PROFILE_CANDIDATE, PROFILE_REJECTED)
    }
    approved_codes = {profile.code for profile in registry.profiles if profile.status == PROFILE_APPROVED}
    universe_codes = {normalize_code(code) for code in (universe or {})}
    report: dict[str, object] = {
        "profile_count": len(registry.profiles),
        "version_count_by_status": status_counts,
        "approved_route_counts": {
            route: sum(
                profile.status == PROFILE_APPROVED and profile.route == route
                for profile in registry.profiles
            )
            for route in ("domestic_fund", "qdii_fund")
        },
        "approved_not_in_universe": sorted(approved_codes - universe_codes) if universe else [],
        "universe_without_approved_profile": sorted(universe_codes - approved_codes) if universe else [],
        "as_of": str(as_of) if as_of is not None else None,
        "active_approved_count": (
            sum(registry.resolve(code, as_of).status == PROFILE_APPROVED for code in approved_codes)
            if as_of is not None else None
        ),
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
    }
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="校验基金画像表（只读）")
    parser.add_argument("--profile-table", type=Path, default=PROFILE_TABLE)
    parser.add_argument("--universe", type=Path, default=_ROOT / "data" / "historical" / "funds_universe.csv")
    parser.add_argument("--as-of", type=str, default=None)
    args = parser.parse_args()

    try:
        registry = FundProfileRegistry.from_csv(args.profile_table)
        universe = load_universe(args.universe)
        report = profile_validation_report(registry, universe, as_of=args.as_of)
    except (OSError, KeyError, ProfileValidationError, ValueError) as exc:
        print(json.dumps({
            "status": "invalid_profile_table",
            "error": str(exc),
            "research_only": True,
            "gate_unlock": False,
            "production_allowed": False,
        }, ensure_ascii=False, indent=2))
        return 2

    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
