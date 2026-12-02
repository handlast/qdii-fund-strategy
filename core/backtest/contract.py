"""Shared research-only result contract for the backtest paths.

The calculation contract is intentionally stronger than the product Gate:
the arithmetic and replay boundaries can be verified locally while source
approval and production credibility remain blocked.
"""

from __future__ import annotations

from collections.abc import Mapping
import math
from typing import Any

import pandas as pd

from core.backtest.canonical import canonical_json_sha256


CALCULATION_STATUS_RESEARCH_CONTRACT_VERIFIED = "RESEARCH_CONTRACT_VERIFIED"
SOURCE_EVIDENCE_STATUS_NOT_PROVEN = "not_proven"
BACKTEST_CREDIBILITY_BLOCKED = "BACKTEST_CREDIBILITY_BLOCKED"
BACKTEST_ELIGIBILITY_BLOCKED = "BACKTEST_ELIGIBILITY_BLOCKED"

PERMISSION_FLAGS = (
    "factor_mining_allowed",
    "optimization_allowed",
    "shadow_allowed",
    "production_allowed",
)

_GATE_BLOCKERS = (
    "adjusted_nav_source_not_approved",
    "source_evidence_not_proven",
    "qdii_calendar_and_fx_unproven",
)

_RESULT_LAYERS = ("calculation", "reproducibility", "research_credibility")
_RESULT_STATUSES = ("pass", "fail", "blocked", "not_run")


def validate_result_gate(
    result: Mapping[str, object], *, trusted_authorization: object = None
) -> dict[str, object]:
    """Validate layered evidence and derive permission independently of a report."""
    layers: dict[str, dict[str, object]] = {}
    for name in _RESULT_LAYERS:
        layer = result.get(name, {"status": "not_run", "reason": "evidence_not_recorded"})
        if not isinstance(layer, Mapping) or layer.get("status") not in _RESULT_STATUSES:
            raise ValueError(f"invalid result Gate status: {name}")
        evidence_keys = ("ref",) if layer["status"] == "pass" else ("reason", "ref")
        if not any(
            isinstance(value := layer.get(key), str) and value.strip()
            for key in evidence_keys
        ):
            raise ValueError(f"missing result Gate evidence: {name}")
        layers[name] = dict(layer)

    claimed_authorization = result.get("existing_production_authorization")
    authorized = (
        type(claimed_authorization) is str
        and claimed_authorization == "granted"
        and type(trusted_authorization) is str
        and trusted_authorization == "granted"
    )
    derived = authorized and all(layer["status"] == "pass" for layer in layers.values())
    if "production_allowed" in result and result["production_allowed"] is not derived:
        raise ValueError("production_allowed conflicts with derived result Gate")
    return {
        **layers,
        "existing_production_authorization": "granted" if authorized else "denied",
        "production_allowed": derived,
    }


def research_result_gate(
    calculation: Mapping[str, object] | None = None,
) -> dict[str, object]:
    return validate_result_gate(
        {
            "calculation": calculation
            if calculation is not None
            else {"status": "not_run", "reason": "calculation_evidence_not_supplied"},
            "reproducibility": {"status": "not_run", "reason": "replay_comparison_not_run"},
            "research_credibility": {
                "status": "blocked",
                "reason": _GATE_BLOCKERS[0],
            },
        }
    )


def research_gate_snapshot() -> dict[str, object]:
    """Return a fresh, complete, fail-closed Gate snapshot."""
    return {
        "eligibility_status": BACKTEST_ELIGIBILITY_BLOCKED,
        "credibility_status": BACKTEST_CREDIBILITY_BLOCKED,
        "gate_status": BACKTEST_CREDIBILITY_BLOCKED,
        "gate_unlock": False,
        "source_approved": False,
        "source_approval_status": "not_approved",
        "adjusted_nav_source_approved": False,
        "blockers": list(_GATE_BLOCKERS),
        **{field: False for field in PERMISSION_FLAGS},
    }


def research_contract_fields(
    *,
    input_manifest_sha256: str,
    return_basis: object,
    timing_contract: Mapping[str, object],
    source_evidence_status: str = SOURCE_EVIDENCE_STATUS_NOT_PROVEN,
) -> dict[str, object]:
    """Build the common result fields without changing Gate permissions."""
    return {
        "calculation_status": CALCULATION_STATUS_RESEARCH_CONTRACT_VERIFIED,
        "source_evidence_status": str(source_evidence_status),
        "gate_snapshot": research_gate_snapshot(),
        "input_manifest_sha256": str(input_manifest_sha256),
        "return_basis": str(return_basis),
        "timing_contract": dict(timing_contract),
        "backtest_credibility": BACKTEST_CREDIBILITY_BLOCKED,
        "research_only": True,
        "gate_unlock": False,
        **{field: False for field in PERMISSION_FLAGS},
        **research_result_gate(),
    }


def input_manifest_sha256_for_nav(
    nav_data: Mapping[str, pd.Series],
    *,
    config: Mapping[str, object] | None = None,
    extra: Mapping[str, object] | None = None,
) -> str:
    """Hash in-memory NAV inputs deterministically for fixture/API callers.

    File-backed callers should pass the hash from ``build_input_manifest``;
    this fallback makes the Python API equally traceable when it receives
    synthetic or already-loaded series.
    """
    records: list[dict[str, object]] = []
    for code in sorted(nav_data, key=str):
        series = nav_data[code]
        index = pd.DatetimeIndex(pd.to_datetime(series.index, errors="coerce"))
        values = pd.to_numeric(series, errors="coerce").to_numpy(dtype=float)
        if len(index) != len(values):
            raise ValueError(f"{code}: NAV index/value length mismatch")
        records.append(
            {
                "code": str(code),
                "dates": [
                    value.isoformat() if not pd.isna(value) else None
                    for value in index
                ],
                "values": [
                    float(value) if math.isfinite(float(value)) else None
                    for value in values
                ],
                "attrs": {
                    str(key): value
                    for key, value in sorted(
                        (getattr(series, "attrs", {}) or {}).items(),
                        key=lambda item: str(item[0]),
                    )
                    if str(key)
                    in {
                        "return_basis",
                        "nav_basis_used",
                        "source_path",
                        "source_metadata",
                        "nav_resolution",
                    }
                },
            }
        )
    payload: dict[str, Any] = {
        "manifest_version": 1,
        "config": dict(config or {}),
        "nav": records,
        "extra": dict(extra or {}),
    }
    return canonical_json_sha256(payload)


__all__ = [
    "BACKTEST_CREDIBILITY_BLOCKED",
    "BACKTEST_ELIGIBILITY_BLOCKED",
    "CALCULATION_STATUS_RESEARCH_CONTRACT_VERIFIED",
    "PERMISSION_FLAGS",
    "SOURCE_EVIDENCE_STATUS_NOT_PROVEN",
    "input_manifest_sha256_for_nav",
    "research_contract_fields",
    "research_gate_snapshot",
    "research_result_gate",
    "validate_result_gate",
]
