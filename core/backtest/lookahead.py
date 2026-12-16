"""Offline prefix-replay scaffold. Pass raw, versioned rows and the whole pipeline."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timezone
import json
import math
import random
from typing import Any

import numpy as np
from threadpoolctl import threadpool_limits

from core.backtest.canonical import (
    canonical_json_bytes,
    canonical_json_sha256,
    canonicalize_json,
)


RowKey = tuple[str, datetime]
Stages = Mapping[str, Mapping[RowKey, Mapping[str, Any]]]
Pipeline = Callable[[list[dict[str, Any]], dict[str, Any]], Stages]


def _utc(value: datetime | str) -> datetime:
    parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    if parsed.utcoffset() is None:
        raise ValueError("replay timestamps must have an explicit timezone")
    return parsed.astimezone(timezone.utc)


def _run(pipeline: Pipeline, rows: bytes, context: bytes, seed: int) -> dict:
    python_state = random.getstate()
    numpy_state = np.random.get_state()
    try:
        random.seed(seed)
        np.random.seed(seed)
        with threadpool_limits(limits=1):
            result = pipeline(json.loads(rows), json.loads(context))
            stages = {}
            for stage, table in result.items():
                normalized = {}
                for (code, dt), values in table.items():
                    key = (code, _utc(dt))
                    if key in normalized:
                        raise ValueError(
                            f"duplicate replay output key at {stage}: {key}"
                        )
                    normalized[key] = canonicalize_json(values)
                stages[stage] = normalized
            return stages
    finally:
        random.setstate(python_state)
        np.random.set_state(numpy_state)


def _compare(
    baseline: Stages,
    replay: Stages,
    exact_columns: frozenset[str],
    atol: float,
    cutoff: datetime | None = None,
) -> tuple[dict | None, dict | None]:
    first = signal_flip = None
    tolerance_drifts: dict[RowKey, dict] = {}
    for stage in dict.fromkeys((*baseline, *replay)):
        if stage not in baseline or stage not in replay:
            first = first or {
                "stage": stage,
                "kind": "missing_stage",
                "baseline": stage in baseline,
                "replay": stage in replay,
            }
            continue
        left, right = baseline[stage], replay[stage]
        for key in sorted(
            left.keys() | right.keys(), key=lambda item: (item[1], item[0])
        ):
            code, dt = key
            if cutoff is not None and cutoff != dt:
                continue
            row = {"stage": stage, "asset": code, "decision_at": dt.isoformat()}
            if key not in left or key not in right:
                first = first or {
                    **row,
                    "kind": "missing_key",
                    "baseline": key in left,
                    "replay": key in right,
                }
                continue
            a, b = left[key], right[key]
            exact_diffs = []
            for column in sorted(a.keys() | b.keys()):
                old, new = a.get(column), b.get(column)
                detail = {**row, "column": column, "baseline": old, "replay": new}
                if column not in a or column not in b:
                    first = first or {**detail, "kind": "missing_column"}
                elif (
                    isinstance(old, (float, np.floating))
                    and not math.isfinite(float(old))
                ) or (
                    isinstance(new, (float, np.floating))
                    and not math.isfinite(float(new))
                ):
                    first = first or {**detail, "kind": "non_finite_float"}
                elif (
                    column in exact_columns
                    or type(old) is not float
                    or type(new) is not float
                ):
                    if type(old) is not type(new) or old != new:
                        difference = {**detail, "kind": "exact_value_changed"}
                        first = first or difference
                        if column in exact_columns:
                            exact_diffs.append(difference)
                elif abs(old - new) > atol:
                    first = first or {**detail, "kind": "float_outside_tolerance"}
                elif old != new:
                    tolerance_drifts.setdefault(key, detail)
            if exact_diffs and key in tolerance_drifts and signal_flip is None:
                signal_flip = {
                    **exact_diffs[0],
                    "kind": "signal_flip_within_tolerance",
                    "nearby_float": tolerance_drifts[key],
                }
    return first, signal_flip


def audit_lookahead(
    rows: Sequence[Mapping[str, Any]],
    pipeline: Pipeline,
    *,
    assets_by_time: Mapping[datetime, Sequence[str]],
    warmup_start: datetime,
    exact_columns: Sequence[str],
    parameters: Mapping[str, Any] | None = None,
    seed: int = 0,
    atol: float = 1e-10,
) -> dict[str, Any]:
    """Rerun each input twice, then compare the full and prefix outputs at each cutoff.

    The callable receives new copies of raw rows and context on each run. Keep all
    vintage rows, with their actual `available_at` timestamps. It must refit from
    those rows, use the supplied seed for model-specific RNGs, avoid external
    reads, and use the same point-in-time universe and warmup from context.
    List stage outputs in execution order and use None for missing values.
    """
    if (
        type(seed) is not int
        or not 0 <= seed < 2**32
        or not math.isfinite(atol)
        or atol < 0
    ):
        raise ValueError("invalid replay seed or absolute tolerance")
    cutoffs = {_utc(at): tuple(assets) for at, assets in assets_by_time.items()}
    if not cutoffs or any(at < _utc(warmup_start) for at in cutoffs):
        raise ValueError("provide decision times on or after warmup_start")
    if len(cutoffs) != len(assets_by_time) or any(
        isinstance(assets, str)
        or any(not isinstance(code, str) or not code.strip() for code in assets)
        or len(set(assets)) != len(assets)
        for assets in assets_by_time.values()
    ):
        raise ValueError("decision times and their asset codes must be distinct")
    context = {
        "assets_by_time": {
            at.isoformat(): list(assets) for at, assets in cutoffs.items()
        },
        "warmup_start": _utc(warmup_start).isoformat(),
        "parameters": dict(parameters or {}),
        "seed": seed,
        "threads": 1,
    }
    config = canonical_json_bytes(context)
    ordered = sorted(
        ((_utc(row["available_at"]), canonical_json_bytes(row)) for row in rows),
        key=lambda item: (item[0], item[1]),
    )
    raw = b"[" + b",".join(payload for _, payload in ordered) + b"]"
    audit = {
        "input_snapshot_sha256": canonical_json_sha256(json.loads(raw)),
        "context_sha256": canonical_json_sha256(context),
        "atol": atol,
        "rtol": 0,
        "cutoffs": [],
    }
    exact = frozenset(exact_columns)
    baseline = _run(pipeline, raw, config, seed)
    discrepancy, flip = _compare(
        baseline, _run(pipeline, raw, config, seed), exact, atol
    )
    if discrepancy is not None:
        return {
            **audit,
            "status": "non_deterministic",
            "first_difference": discrepancy,
            "signal_flip": flip,
        }

    status = "pass"
    not_evaluable: list[dict[str, object]] = []
    for cutoff in sorted(cutoffs):
        prefix = (
            b"[" + b",".join(payload for at, payload in ordered if at <= cutoff) + b"]"
        )
        replay = _run(pipeline, prefix, config, seed)
        discrepancy, flip = _compare(
            replay, _run(pipeline, prefix, config, seed), exact, atol
        )
        if discrepancy is not None:
            return {
                **audit,
                "status": "non_deterministic",
                "cutoff": cutoff.isoformat(),
                "first_difference": discrepancy,
                "signal_flip": flip,
            }
        discrepancy, flip = _compare(baseline, replay, exact, atol, cutoff)
        expected = {(code, cutoff) for code in cutoffs[cutoff]}
        complete = set(expected)
        unexpected_keys: set[RowKey] = set()
        for table in replay.values():
            observed = {(code, at) for code, at in table if at == cutoff}
            complete.intersection_update(observed)
            unexpected_keys.update(key for key in observed if key not in expected)
        missing_keys = expected - complete
        coverage_complete = bool(expected) and not missing_keys and not unexpected_keys
        record: dict[str, object] = {
            "decision_at": cutoff.isoformat(),
            "rows_available": sum(at <= cutoff for at, _ in ordered),
            "assets_evaluated": len(complete),
            "missing_assets": sorted(code for code, _ in missing_keys),
            "unexpected_assets": sorted(code for code, _ in unexpected_keys),
            "first_difference": discrepancy,
            "signal_flip": flip,
        }
        if discrepancy is not None:
            record["status"] = "candidate_difference"
        elif not coverage_complete:
            record["status"] = "not_evaluable"
        else:
            record["status"] = "pass"
        audit["cutoffs"].append(record)
        if not coverage_complete:
            not_evaluable.append(
                {
                    "decision_at": cutoff.isoformat(),
                    "missing_assets": record["missing_assets"],
                    "unexpected_assets": record["unexpected_assets"],
                }
            )
        if discrepancy is not None:
            status = "candidate_difference"
        elif status == "pass" and not coverage_complete:
            status = "not_evaluable"
    return {
        **audit,
        "status": status,
        "not_evaluable_count": len(not_evaluable),
        "not_evaluable": not_evaluable,
    }
