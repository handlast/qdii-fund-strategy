"""Frozen NAV quality standards for research-only fund studies.

Technical data quality and source admission are separate decisions.  This
module freezes the former so screening, cohort selection, and reports can
refer to one explicit contract without silently changing thresholds.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class NavQualityStandard:
    """Minimum technical quality for the full-fund strategy research lane."""

    standard_id: str = "unit_nav_strategy_research_v1"
    return_basis: str = "unit_nav_unadjusted_research_only"
    min_observations: int = 1_260
    min_history_years: float = 5.0
    max_gap_days: int = 45
    require_explicit_unit_nav: bool = True
    require_positive_finite_values: bool = True
    require_unique_strict_dates: bool = True
    require_csv_hash: bool = True
    require_sidecar_hash: bool = True
    reject_acc_nav_mixing: bool = True
    reject_adjusted_nav_mixing: bool = True

    def __post_init__(self) -> None:
        if self.min_observations < 1:
            raise ValueError("min_observations must be positive")
        if self.min_history_years < 0:
            raise ValueError("min_history_years must be non-negative")
        if self.max_gap_days < 1:
            raise ValueError("max_gap_days must be positive")

    def as_dict(self) -> dict[str, Any]:
        return {
            "standard_id": self.standard_id,
            "return_basis": self.return_basis,
            "min_observations": self.min_observations,
            "min_history_years": self.min_history_years,
            "max_gap_days": self.max_gap_days,
            "require_explicit_unit_nav": self.require_explicit_unit_nav,
            "require_positive_finite_values": self.require_positive_finite_values,
            "require_unique_strict_dates": self.require_unique_strict_dates,
            "require_csv_hash": self.require_csv_hash,
            "require_sidecar_hash": self.require_sidecar_hash,
            "reject_acc_nav_mixing": self.reject_acc_nav_mixing,
            "reject_adjusted_nav_mixing": self.reject_adjusted_nav_mixing,
            "research_only": True,
            "gate_unlock": False,
            "production_allowed": False,
        }


FULL_FUND_RESEARCH_STANDARD = NavQualityStandard()


__all__ = ["FULL_FUND_RESEARCH_STANDARD", "NavQualityStandard"]
