from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from core.metrics import (
    NavBasisError,
    ensure_homogeneous_nav_basis,
    resolve_nav_basis,
)


def _source(basis: str | None = None, **extra: object) -> dict[str, object]:
    result: dict[str, object] = {
        "source_id": "synthetic-provider",
        "source_version": "fixture-v1",
    }
    if basis is not None:
        result["return_basis"] = basis
    result.update(extra)
    return result


def _blocked_gate(**extra: object) -> dict[str, object]:
    result: dict[str, object] = {
        "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
        "gate_unlock": False,
        "production_allowed": False,
    }
    result.update(extra)
    return result


def _nav_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=3, freq="D"),
            "unit_nav": [1.0, 0.98, 1.02],
            "acc_nav": [1.0, 1.01, 1.04],
            "adjusted_nav": [1.0, 1.02, 1.06],
        }
    )


def test_approved_adjusted_nav_requires_an_unlocked_gate() -> None:
    resolution = resolve_nav_basis(
        _nav_frame(),
        purpose="return_metric",
        mode="credible_production",
        source_metadata=_source(
            "adjusted_nav",
            source_approved=True,
            production_allowed=True,
        ),
        gate_snapshot=_blocked_gate(
            gate_status="READY",
            gate_unlock=True,
            production_allowed=True,
            source_approved=True,
        ),
        required_dates=pd.date_range("2024-01-01", periods=3),
        code="SYN001",
    )

    assert resolution.selected_column == "adjusted_nav"
    assert resolution.nav_basis_used == "adjusted_nav"
    assert resolution.metadata["return_basis"] == "adjusted_nav"
    assert resolution.metadata["research_only"] is False
    assert resolution.metadata["production_allowed"] is True
    assert resolution.metadata["coverage_start"] == "2024-01-01"
    assert resolution.metadata["coverage_end"] == "2024-01-03"
    assert resolution.metadata["row_count"] == 3
    assert resolution.metadata["code"] == "SYN001"


def test_blocked_gate_rejects_adjusted_nav_even_with_source_flags() -> None:
    with pytest.raises(NavBasisError, match="Gate"):
        resolve_nav_basis(
            _nav_frame(),
            purpose="return_metric",
            mode="credible_production",
            source_metadata=_source(
                "adjusted_nav",
                source_approved=True,
                production_allowed=True,
            ),
            gate_snapshot=_blocked_gate(
                source_approved=True,
                production_allowed=True,
            ),
        )


def test_research_basis_must_be_explicit_and_is_marked() -> None:
    acc = resolve_nav_basis(
        _nav_frame(),
        purpose="factor_research",
        mode="research_only",
        source_metadata=_source("acc_nav_research_only"),
        gate_snapshot=_blocked_gate(),
    )
    candidate = resolve_nav_basis(
        _nav_frame(),
        purpose="return_metric",
        mode="research_only",
        source_metadata=_source("adjusted_nav_research_candidate"),
        gate_snapshot=_blocked_gate(),
    )

    assert acc.selected_column == "acc_nav"
    assert acc.metadata["return_basis"] == "acc_nav_research_only"
    assert acc.metadata["research_only"] is True
    assert acc.metadata["degraded"] is True
    assert candidate.metadata["return_basis"] == "adjusted_nav_research_candidate"
    assert candidate.metadata["production_allowed"] is False

    with pytest.raises(NavBasisError, match="explicit research"):
        resolve_nav_basis(
            _nav_frame(),
            purpose="return_metric",
            mode="research_only",
            source_metadata=_source("acc_nav"),
            gate_snapshot=_blocked_gate(),
        )


def test_legacy_unit_nav_is_valid_for_research_and_execution_only() -> None:
    frame = _nav_frame()[["date", "unit_nav"]].rename(columns={"unit_nav": "nav"})
    research = resolve_nav_basis(
        frame,
        purpose="signal_research",
        mode="research_only",
        source_metadata=_source("unit_nav_unadjusted_research_only"),
        gate_snapshot=_blocked_gate(),
    )
    execution = resolve_nav_basis(
        frame,
        purpose="execution_price",
        mode="research_only",
        source_metadata=_source(),
        gate_snapshot=_blocked_gate(),
    )

    assert research.selected_column == "nav"
    assert research.nav_basis_used == "unit_nav"
    assert research.metadata["return_basis"] == "unit_nav_unadjusted_research_only"
    assert execution.selected_column == "nav"
    assert execution.metadata["return_basis"] == "execution_price_unit_nav"
    assert execution.metadata["purpose"] == "execution_price"


@pytest.mark.parametrize(
    "basis",
    ["acc_nav_research_only", "adjusted_nav_research_candidate"],
)
def test_execution_price_rejects_return_bases(basis: str) -> None:
    with pytest.raises(NavBasisError, match="execution_price"):
        resolve_nav_basis(
            _nav_frame(),
            purpose="execution_price",
            mode="research_only",
            source_metadata=_source(basis),
            gate_snapshot=_blocked_gate(),
        )


def test_missing_metadata_and_implicit_fallback_fail_closed() -> None:
    with pytest.raises(NavBasisError, match="source_metadata"):
        resolve_nav_basis(
            _nav_frame(),
            purpose="factor_research",
            mode="research_only",
            source_metadata=None,
            gate_snapshot=_blocked_gate(),
        )

    with pytest.raises(NavBasisError, match="explicit research"):
        resolve_nav_basis(
            _nav_frame(),
            purpose="factor_research",
            mode="research_only",
            source_metadata=_source(),
            gate_snapshot=_blocked_gate(),
        )


def test_explicit_fallback_is_recorded_and_not_silent() -> None:
    frame = _nav_frame()[["date", "unit_nav"]]
    resolution = resolve_nav_basis(
        frame,
        purpose="factor_research",
        mode="research_only",
        source_metadata=_source(
            "acc_nav_research_only",
            allow_fallback=True,
            fallback_basis="unit_nav_unadjusted_research_only",
            fallback_reason="acc_nav_source_missing_in_fixture",
        ),
        gate_snapshot=_blocked_gate(),
    )

    assert resolution.selected_column == "unit_nav"
    assert resolution.metadata["fallback_from"] == "acc_nav_research_only"
    assert resolution.metadata["fallback_reason"] == "acc_nav_source_missing_in_fixture"


def test_invalid_dates_values_and_coverage_are_rejected() -> None:
    duplicate = _nav_frame().copy()
    duplicate.loc[1, "date"] = duplicate.loc[0, "date"]
    with pytest.raises(ValueError, match="duplicate date"):
        resolve_nav_basis(
            duplicate,
            purpose="return_metric",
            mode="research_only",
            source_metadata=_source("acc_nav_research_only"),
            gate_snapshot=_blocked_gate(),
        )

    non_increasing = _nav_frame().iloc[[1, 0, 2]].reset_index(drop=True)
    with pytest.raises(ValueError, match="strictly increasing"):
        resolve_nav_basis(
            non_increasing,
            purpose="return_metric",
            mode="research_only",
            source_metadata=_source("acc_nav_research_only"),
            gate_snapshot=_blocked_gate(),
        )

    bad_value = _nav_frame().copy()
    bad_value.loc[1, "acc_nav"] = np.nan
    with pytest.raises(ValueError, match="numeric and > 0"):
        resolve_nav_basis(
            bad_value,
            purpose="return_metric",
            mode="research_only",
            source_metadata=_source("acc_nav_research_only"),
            gate_snapshot=_blocked_gate(),
        )

    non_positive = _nav_frame().copy()
    non_positive.loc[1, "acc_nav"] = 0.0
    with pytest.raises(ValueError, match="numeric and > 0"):
        resolve_nav_basis(
            non_positive,
            purpose="return_metric",
            mode="research_only",
            source_metadata=_source("acc_nav_research_only"),
            gate_snapshot=_blocked_gate(),
        )

    with pytest.raises(NavBasisError, match="missing required dates"):
        resolve_nav_basis(
            _nav_frame(),
            purpose="return_metric",
            mode="research_only",
            source_metadata=_source("acc_nav_research_only"),
            gate_snapshot=_blocked_gate(),
            required_dates=["2024-01-01", "2024-01-04"],
        )


def test_mixed_basis_aggregation_is_rejected() -> None:
    frame = _nav_frame()
    acc = resolve_nav_basis(
        frame,
        purpose="return_metric",
        mode="research_only",
        source_metadata=_source("acc_nav_research_only"),
        gate_snapshot=_blocked_gate(),
        code="ACC",
    )
    unit = resolve_nav_basis(
        frame,
        purpose="return_metric",
        mode="research_only",
        source_metadata=_source("unit_nav_unadjusted_research_only"),
        gate_snapshot=_blocked_gate(),
        code="UNIT",
    )

    with pytest.raises(NavBasisError, match="mixed NAV bases"):
        ensure_homogeneous_nav_basis({"ACC": acc, "UNIT": unit})


def test_resolution_metadata_is_attached_to_series_and_preserves_dates() -> None:
    resolution = resolve_nav_basis(
        _nav_frame(),
        purpose="benchmark_return",
        mode="research_only",
        source_metadata=_source("acc_nav_research_only"),
        gate_snapshot=_blocked_gate(),
        code="BENCH",
    )

    assert resolution.series.attrs["nav_resolution"] == resolution.metadata
    assert resolution.series.index.equals(pd.DatetimeIndex(pd.date_range("2024-01-01", periods=3)))
    assert resolution.series.attrs["return_basis"] == "acc_nav_research_only"


def test_migrated_research_entry_points_fail_closed_without_metadata() -> None:
    from scripts import factor_walkforward, ic_all_sources

    frame = _nav_frame()[["date", "unit_nav"]].rename(columns={"unit_nav": "nav"})
    with pytest.raises(NavBasisError, match="metadata"):
        factor_walkforward._research_nav_series(frame, "SYN001")
    with pytest.raises(NavBasisError, match="metadata"):
        ic_all_sources._resolve_research_nav(frame, "SYN001")


def test_trading_product_helper_keeps_return_and_execution_nav_separate() -> None:
    from core.trading.engine import _resolve_return_and_execution_nav

    frame = _nav_frame().copy()
    frame.attrs.update(
        {
            "return_nav_selection": {"return_basis": "adjusted_nav"},
            "source_metadata": {
                "source_id": "synthetic-provider",
                "source_version": "fixture-v1",
            },
            "gate_snapshot": _blocked_gate(),
        }
    )

    return_series, execution_series, return_metadata, execution_metadata = (
        _resolve_return_and_execution_nav(frame, "SYN001")
    )

    assert return_series.name == "adjusted_nav"
    assert execution_series.name == "unit_nav"
    assert return_metadata["return_basis"] == "adjusted_nav_research_candidate"
    assert execution_metadata["return_basis"] == "execution_price_unit_nav"
    assert return_metadata["purpose"] == "signal_research"
    assert execution_metadata["purpose"] == "execution_price"


def test_api_factor_nav_wide_rejects_mixed_basis_before_aggregation() -> None:
    from api.server import _factor_nav_wide

    acc = _nav_frame().copy()
    acc.attrs.update(
        {
            "return_nav_selection": {"return_basis": "acc_nav_research_only"},
            "source_metadata": _source("acc_nav_research_only"),
            "gate_snapshot": _blocked_gate(),
        }
    )
    unit = _nav_frame()[["date", "unit_nav"]].rename(columns={"unit_nav": "nav"})
    unit.attrs.update(
        {
            "return_nav_selection": {"return_basis": "unit_nav_unadjusted_research_only"},
            "source_metadata": _source("unit_nav_unadjusted_research_only"),
            "gate_snapshot": _blocked_gate(),
        }
    )

    with pytest.raises(NavBasisError, match="mixed bases"):
        _factor_nav_wide({"ACC": acc, "UNIT": unit})
