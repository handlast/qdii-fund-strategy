"""Run a chronology-safe, research-only policy-factor association lane.

The construction panel is a candidate target/event view.  This script turns
it into a reproducible industry-index research panel and applies common event
study diagnostics: strict post-publication entry, market-adjusted returns,
pooled rank correlation, and per-date cross-sectional Spearman IC.

The default ``post_hoc`` mode is deliberately not a backtest.  Existing probe
records use ``snapshot.retrieved_at`` as a retrospective extraction time, so
they cannot supply a historically available signal.  The mode uses the
published date only as an explicitly labelled event-study proxy and keeps all
outputs under ``tmp``.  ``formal`` mode refuses to run until every input event
has an explicitly trusted historical availability timestamp.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.local_research_store import LocalResearchStoreError  # noqa: E402
from core.policy_persistence import (  # noqa: E402
    DEFAULT_POLICY_DATASET_ID,
    POLICY_PANEL_VIEW_TYPE,
    latest_view_path,
    latest_view_paths,
)


DEFAULT_STORE_ROOT = ROOT / "data" / "research" / "persistent_store"
DEFAULT_EVENTS_FALLBACK = (
    ROOT
    / "tmp"
    / "policy_5y_backfill_20260827_r01"
    / "policy_event_factor_panel_20260830_r02"
    / "policy_event_candidates.jsonl"
)
DEFAULT_INDUSTRY_DIR = ROOT / "data" / "raw" / "market" / "industry_ths"
DEFAULT_OUTPUT_DIR = ROOT / "tmp" / "policy_factor_research_20260830_r01"
FACTOR_NAME = "policy.event_signed_strength"
FACTOR_VERSION = "policy-factor-research-v1"
HORIZONS = (1, 5, 20)
SIGNAL_MODES = ("event_impulse", "trailing_decay")
DEFAULT_DECAY_WINDOW = 20
DEFAULT_DECAY_HALF_LIFE = 10.0


class PolicyFactorResearchError(RuntimeError):
    """Raised when research input contracts cannot be satisfied safely."""


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise PolicyFactorResearchError(f"missing JSONL input: {path}")
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise PolicyFactorResearchError(f"invalid JSONL at {path}:{line_number}") from exc
        if not isinstance(value, dict):
            raise PolicyFactorResearchError(f"JSONL row must be an object at {path}:{line_number}")
        rows.append(value)
    return rows


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    path.write_text(
        "".join(_canonical(dict(row)) + "\n" for row in rows),
        encoding="utf-8",
        newline="\n",
    )


def _safe_output_dir(path: Path) -> bool:
    try:
        path.resolve().relative_to((ROOT / "tmp").resolve())
    except ValueError:
        return False
    return path.name.startswith("policy_factor_research_")


def _research_input_hashes(
    events_path: Path,
    industry_dir: Path,
    industry_paths: Mapping[str, Path] | None,
) -> dict[str, Any]:
    event_hash = _sha256(events_path)
    if industry_paths is None:
        files = sorted(industry_dir.glob("*.csv"))
        industry_hashes = {path.stem: _sha256(path) for path in files}
    else:
        industry_hashes = {
            str(code): _sha256(path)
            for code, path in sorted(industry_paths.items())
        }
    return {"events": event_hash, "industry_files": industry_hashes}


def _default_output_dir(
    base: Path,
    input_hashes: Mapping[str, Any],
    research_config: Mapping[str, Any] | None = None,
) -> Path:
    manifest_path = base / "manifest.json"
    if not manifest_path.is_file():
        return base
    try:
        prior = json.loads(manifest_path.read_text(encoding="utf-8"))
        inputs = prior.get("inputs") or {}
        prior_hashes = {
            "events": str((inputs.get("events") or {}).get("sha256") or ""),
            "industry_files": {
                str(item.get("code")): str(item.get("sha256") or "")
                for item in inputs.get("industry_files") or []
                if isinstance(item, Mapping)
            },
        }
        prior_config = prior.get("research_config") or {}
    except (OSError, json.JSONDecodeError) as exc:
        raise PolicyFactorResearchError(
            f"existing research manifest is unreadable: {manifest_path}"
        ) from exc
    if prior_hashes == dict(input_hashes) and prior_config == dict(research_config or {}):
        return base
    fingerprint = hashlib.sha256(
        _canonical(
            {
                "input_hashes": dict(input_hashes),
                "research_config": dict(research_config or {}),
            }
        ).encode("utf-8")
    ).hexdigest()[:16]
    return base.with_name(f"{base.name}_{fingerprint}")


def _parse_date(value: Any) -> pd.Timestamp | None:
    if value in (None, ""):
        return None
    parsed = pd.to_datetime(value, errors="coerce", utc=True)
    if pd.isna(parsed):
        return None
    return pd.Timestamp(parsed).tz_convert(None).normalize()


def _finite(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _unique_codes(event: Mapping[str, Any]) -> list[str]:
    codes: list[str] = []
    seen: set[str] = set()
    for candidate in event.get("ths_candidates") or []:
        if not isinstance(candidate, Mapping):
            continue
        code = str(candidate.get("ths_code") or "").strip()
        if code and code not in seen:
            seen.add(code)
            codes.append(code)
    return sorted(codes)


def _availability_summary(statuses: Iterable[Any]) -> str:
    values = {str(value).strip() for value in statuses if str(value).strip()}
    if values == {"historical_timestamp"}:
        return "historical_timestamp"
    if values == {"retrospective_retrieval_only"}:
        return "retrospective_retrieval_only"
    if values == {"unverified_source"}:
        return "unverified_source"
    if values == {"missing"} or not values:
        return "missing"
    return "mixed"


def _validate_candidate_event(event: Mapping[str, Any]) -> None:
    if event.get("candidate_status") != "candidate_only":
        raise PolicyFactorResearchError("research input contains a non-candidate event")
    if event.get("target_id_assigned") is not False:
        raise PolicyFactorResearchError("research input contains an assigned target_id")
    if event.get("mapping_changes_applied") is not False:
        raise PolicyFactorResearchError("research input contains applied mapping changes")
    if event.get("research_only") is not True:
        raise PolicyFactorResearchError("research input event is not explicitly research_only")
    if event.get("production_allowed") is True:
        raise PolicyFactorResearchError("research input event allows production")


def build_factor_panel(
    events: Sequence[Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Allocate candidate event strength across explicit THS candidates."""

    by_key: dict[tuple[str, str], dict[str, Any]] = {}
    skipped: Counter[str] = Counter()
    for event in events:
        _validate_candidate_event(event)
        event_date = _parse_date(event.get("event_date") or event.get("published_at"))
        if event_date is None:
            skipped["invalid_event_date"] += 1
            continue
        score = _finite(event.get("signed_strength_sum"))
        if score is None:
            skipped["invalid_signed_strength"] += 1
            continue
        codes = _unique_codes(event)
        if not codes:
            skipped["no_ths_candidate"] += 1
            continue
        weight = score / len(codes)
        status = str(event.get("signal_availability_status") or "missing")
        for code in codes:
            key = (event_date.strftime("%Y-%m-%d"), code)
            row = by_key.setdefault(
                key,
                {
                    "schema_version": 1,
                    "factor_name": FACTOR_NAME,
                    "factor_version": FACTOR_VERSION,
                    "event_date": key[0],
                    "ths_code": code,
                    "factor_value": 0.0,
                    "event_count": 0,
                    "event_ids": set(),
                    "doc_ids": set(),
                    "source_record_ids": set(),
                    "availability_statuses": set(),
                    "signal_available_at": set(),
                    "research_only": True,
                },
            )
            row["factor_value"] += weight
            row["event_count"] += 1
            event_id = str(event.get("event_id") or "").strip()
            if event_id:
                row["event_ids"].add(event_id)
            doc_id = str(event.get("doc_id") or "").strip()
            if doc_id:
                row["doc_ids"].add(doc_id)
            row["source_record_ids"].update(
                str(item) for item in event.get("source_record_ids") or [] if item
            )
            row["availability_statuses"].add(status)
            row["signal_available_at"].update(
                str(item) for item in event.get("signal_available_at") or [] if item
            )

    output: list[dict[str, Any]] = []
    for key in sorted(by_key):
        row = by_key[key]
        output.append(
            {
                "schema_version": row["schema_version"],
                "factor_name": row["factor_name"],
                "factor_version": row["factor_version"],
                "event_date": row["event_date"],
                "ths_code": row["ths_code"],
                "factor_value": round(float(row["factor_value"]), 8),
                "event_count": int(row["event_count"]),
                "event_ids": sorted(row["event_ids"]),
                "doc_ids": sorted(row["doc_ids"]),
                "source_record_ids": sorted(row["source_record_ids"]),
                "signal_availability_status": _availability_summary(row["availability_statuses"]),
                "signal_available_at": sorted(row["signal_available_at"]),
                "research_only": True,
            }
        )
    summary = {
        "input_event_count": len(events),
        "factor_row_count": len(output),
        "factor_date_count": len({row["event_date"] for row in output}),
        "mapped_ths_code_count": len({row["ths_code"] for row in output}),
        "skipped_event_reasons": dict(sorted(skipped.items())),
        "availability_status_counts": dict(
            sorted(Counter(row["signal_availability_status"] for row in output).items())
        ),
    }
    return output, summary


def build_decay_factor_panel(
    impulse_rows: Sequence[Mapping[str, Any]],
    closes: Mapping[str, pd.Series],
    *,
    window: int = DEFAULT_DECAY_WINDOW,
    half_life: float = DEFAULT_DECAY_HALF_LIFE,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Carry each event impulse forward with an explicit trading-day decay.

    The first market date on or after an event is age zero.  Events before the
    loaded market history are excluded rather than being projected into the
    first available price.  This is still a published-date post-hoc proxy;
    the function does not manufacture historical signal availability.
    """

    if window < 1 or half_life <= 0 or not math.isfinite(float(half_life)):
        raise PolicyFactorResearchError(
            "decay window must be positive and half_life must be finite and positive"
        )
    if not closes:
        raise PolicyFactorResearchError("no industry closes loaded")
    calendar = next(iter(closes.values())).index
    if calendar.empty:
        raise PolicyFactorResearchError("industry calendar is empty")

    pulses: dict[str, list[tuple[int, Mapping[str, Any]]]] = defaultdict(list)
    excluded_before_history = 0
    for row in impulse_rows:
        event_date = _parse_date(row.get("event_date"))
        code = str(row.get("ths_code") or "").strip()
        if event_date is None or code not in closes:
            continue
        event_position = int(calendar.searchsorted(event_date, side="left"))
        if event_position >= len(calendar):
            continue
        if calendar[event_position] > event_date and event_position == 0:
            excluded_before_history += 1
            continue
        pulses[code].append((event_position, row))

    output: list[dict[str, Any]] = []
    decay_constant = math.log(2.0) / float(half_life)
    for position, signal_date in enumerate(calendar):
        for code, code_pulses in pulses.items():
            value = 0.0
            event_count = 0
            event_ids: set[str] = set()
            doc_ids: set[str] = set()
            source_record_ids: set[str] = set()
            statuses: set[str] = set()
            available_at: set[str] = set()
            source_dates: set[str] = set()
            for event_position, pulse in code_pulses:
                age = position - event_position
                if age < 0 or age >= window:
                    continue
                event_count += 1
                value += float(pulse["factor_value"]) * math.exp(-decay_constant * age)
                event_ids.update(str(item) for item in pulse.get("event_ids") or [] if item)
                doc_ids.update(str(item) for item in pulse.get("doc_ids") or [] if item)
                source_record_ids.update(
                    str(item) for item in pulse.get("source_record_ids") or [] if item
                )
                statuses.add(str(pulse.get("signal_availability_status") or "missing"))
                available_at.update(
                    str(item) for item in pulse.get("signal_available_at") or [] if item
                )
                source_dates.add(str(pulse.get("event_date") or ""))
            if not source_dates:
                continue
            output.append(
                {
                    "schema_version": 1,
                    "factor_name": FACTOR_NAME,
                    "factor_version": FACTOR_VERSION,
                    "event_date": signal_date.strftime("%Y-%m-%d"),
                    "ths_code": code,
                    "factor_value": round(value, 8),
                    "event_count": event_count,
                    "event_ids": sorted(event_ids),
                    "doc_ids": sorted(doc_ids),
                    "source_record_ids": sorted(source_record_ids),
                    "source_event_dates": sorted(source_dates),
                    "signal_availability_status": _availability_summary(statuses),
                    "signal_available_at": sorted(available_at),
                    "signal_method": "trailing_decay",
                    "lookback_trading_days": int(window),
                    "half_life_trading_days": float(half_life),
                    "research_only": True,
                }
            )

    summary = {
        "input_event_factor_row_count": len(impulse_rows),
        "factor_row_count": len(output),
        "factor_date_count": len({row["event_date"] for row in output}),
        "mapped_ths_code_count": len({row["ths_code"] for row in output}),
        "skipped_event_reasons": {
            "before_industry_history": excluded_before_history,
        },
        "availability_status_counts": dict(
            sorted(Counter(row["signal_availability_status"] for row in output).items())
        ),
        "signal_method": "trailing_decay",
        "lookback_trading_days": int(window),
        "half_life_trading_days": float(half_life),
    }
    return output, summary


def _load_industry_files(
    files: Sequence[tuple[str, Path]],
    *,
    require_same_calendar: bool = True,
) -> dict[str, pd.Series]:
    """Load industry close series without forward fill.

    The factor IC lane keeps its strict same-calendar contract by default.
    Event-study callers may opt out and align the loaded series to their
    common complete calendar before comparing windows.
    """

    if not files:
        raise PolicyFactorResearchError("no industry index files supplied")
    loaded: dict[str, pd.Series] = {}
    calendar: pd.DatetimeIndex | None = None
    for code, path in files:
        if not path.exists():
            raise PolicyFactorResearchError(f"missing mapped industry index: {path}")
        try:
            frame = pd.read_csv(path)
        except (OSError, pd.errors.ParserError, ValueError) as exc:
            raise PolicyFactorResearchError(f"cannot read industry index: {path}") from exc
        if not {"date", "close"}.issubset(frame.columns):
            raise PolicyFactorResearchError(f"industry index missing date/close: {path}")
        dates = pd.to_datetime(frame["date"], errors="coerce").dt.normalize()
        close = pd.to_numeric(frame["close"], errors="coerce")
        if dates.isna().any() or close.isna().any() or (close <= 0).any():
            raise PolicyFactorResearchError(f"invalid date/close values: {path}")
        if dates.duplicated().any():
            raise PolicyFactorResearchError(f"duplicate industry dates: {path}")
        frame = pd.DataFrame({"date": dates, "close": close}).sort_values("date")
        index = pd.DatetimeIndex(frame["date"])
        if calendar is None:
            calendar = index
        elif require_same_calendar and not index.equals(calendar):
            raise PolicyFactorResearchError(f"industry calendars differ: {path}")
        loaded[code] = pd.Series(frame["close"].to_numpy(dtype=float), index=index, name=code)
    return loaded


def load_industry_closes(industry_dir: Path, codes: Iterable[str] | None = None) -> dict[str, pd.Series]:
    requested = sorted({str(code).strip() for code in codes or [] if str(code).strip()})
    paths = (
        [(code, industry_dir / f"{code}.csv") for code in requested]
        if requested
        else [(path.stem, path) for path in sorted(industry_dir.glob("*.csv"))]
    )
    return _load_industry_files(paths)


def load_industry_closes_from_store(
    store_root: Path,
    *,
    dataset_id: str | None = DEFAULT_POLICY_DATASET_ID,
) -> dict[str, pd.Series]:
    persisted = latest_view_paths(
        store_root,
        view_type="industry_input",
        logical_prefix="industry.close.",
        dataset_id=dataset_id,
    )
    if not persisted:
        raise PolicyFactorResearchError("no persisted industry input views")
    files = {
        logical_name.rsplit(".", 1)[-1]: path
        for logical_name, path in persisted.items()
    }
    if len(files) != 90 or len(files) != len(persisted):
        raise PolicyFactorResearchError(
            f"persisted industry input set is incomplete: {len(files)} files; expected 90"
        )
    return _load_industry_files(sorted(files.items()))


def _forward_window(
    series: pd.Series,
    event_date: pd.Timestamp,
    horizon: int,
) -> tuple[pd.Timestamp, pd.Timestamp, float] | None:
    """Use the first close strictly after the publication date as entry."""

    if horizon < 1:
        raise ValueError("horizon must be positive")
    if series.empty or series.index[0] > event_date:
        return None
    position = int(series.index.searchsorted(event_date, side="right"))
    exit_position = position + horizon
    if position >= len(series) or exit_position >= len(series):
        return None
    start = _finite(series.iloc[position])
    finish = _finite(series.iloc[exit_position])
    if start is None or finish is None or start <= 0 or finish <= 0:
        return None
    return (
        pd.Timestamp(series.index[position]),
        pd.Timestamp(series.index[exit_position]),
        finish / start - 1.0,
    )


def _forward_positions(
    series: pd.Series,
    event_date: pd.Timestamp,
    horizon: int,
) -> tuple[int, int] | None:
    if series.empty or series.index[0] > event_date:
        return None
    position = int(series.index.searchsorted(event_date, side="right"))
    exit_position = position + horizon
    if position >= len(series) or exit_position >= len(series):
        return None
    return position, exit_position


def _spearman(
    values: Sequence[float],
    returns: Sequence[float],
    *,
    min_obs: int,
) -> float | None:
    x = np.asarray(values, dtype=float)
    y = np.asarray(returns, dtype=float)
    mask = np.isfinite(x) & np.isfinite(y)
    x, y = x[mask], y[mask]
    if len(x) < min_obs:
        return None
    rx = pd.Series(x).rank(method="average").to_numpy(dtype=float)
    ry = pd.Series(y).rank(method="average").to_numpy(dtype=float)
    if np.std(rx) <= 1e-12 or np.std(ry) <= 1e-12:
        return None
    value = float(np.corrcoef(rx, ry)[0, 1])
    return value if math.isfinite(value) else None


def _return_stats(values: Sequence[float]) -> dict[str, Any]:
    arr = np.asarray(values, dtype=float)
    arr = arr[np.isfinite(arr)]
    if not len(arr):
        return {"n": 0, "mean": None, "median": None, "positive_pct": None}
    return {
        "n": int(len(arr)),
        "mean": round(float(arr.mean()), 8),
        "median": round(float(np.median(arr)), 8),
        "positive_pct": round(float((arr > 0).mean()), 6),
    }


def _ic_summary(
    period_rows: Sequence[Mapping[str, Any]],
    min_periods: int,
    *,
    total_periods: int | None = None,
) -> dict[str, Any]:
    values = np.asarray(
        [float(row["ic"]) for row in period_rows if _finite(row.get("ic")) is not None],
        dtype=float,
    )
    mean = float(values.mean()) if len(values) else None
    std = float(values.std(ddof=1)) if len(values) > 1 else None
    icir = mean / std if mean is not None and std and std > 0 else None
    valid_rows = [
        row for row in period_rows if _finite(row.get("ic")) is not None
    ]
    active_median = (
        float(np.median([int(row.get("n_active", 0)) for row in valid_rows]))
        if valid_rows
        else None
    )
    return {
        "mean_ic": round(mean, 8) if mean is not None else None,
        "ic_std": round(std, 8) if std is not None else None,
        "icir": round(icir, 8) if icir is not None else None,
        "positive_pct": round(float((values > 0).mean()), 6) if len(values) else None,
        "n_valid_periods": int(len(values)),
        "n_total_periods": len(period_rows) if total_periods is None else int(total_periods),
        "min_required_periods": int(min_periods),
        "valid": bool(len(values) >= min_periods),
        "status": "ok" if len(values) >= min_periods else "insufficient_valid_periods",
        "sparse_signal": bool(active_median is not None and active_median < 2),
        "n_active_min": (
            int(min(int(row.get("n_active", 0)) for row in valid_rows))
            if valid_rows
            else None
        ),
        "n_active_median": (
            active_median
        ),
        "n_active_max": (
            int(max(int(row.get("n_active", 0)) for row in valid_rows))
            if valid_rows
            else None
        ),
    }


def _split_dates(dates: Sequence[str]) -> dict[str, list[str]]:
    ordered = sorted(set(dates))
    if len(ordered) < 3:
        return {"train": ordered, "validation": [], "holdout": []}
    first = max(1, int(len(ordered) * 0.6))
    second = max(first + 1, int(len(ordered) * 0.8))
    second = min(second, len(ordered) - 1)
    return {
        "train": ordered[:first],
        "validation": ordered[first:second],
        "holdout": ordered[second:],
    }


def _build_observations(
    factor_rows: Sequence[Mapping[str, Any]],
    closes: Mapping[str, pd.Series],
    benchmark: pd.Series,
) -> dict[int, list[dict[str, Any]]]:
    output: dict[int, list[dict[str, Any]]] = {horizon: [] for horizon in HORIZONS}
    for row in factor_rows:
        event_date = _parse_date(row.get("event_date"))
        code = str(row.get("ths_code") or "").strip()
        factor_value = _finite(row.get("factor_value"))
        if event_date is None or not code or factor_value is None:
            continue
        series = closes.get(code)
        if series is None:
            raise PolicyFactorResearchError(f"factor code has no loaded close series: {code}")
        for horizon in HORIZONS:
            asset_window = _forward_window(series, event_date, horizon)
            benchmark_window = _forward_window(benchmark, event_date, horizon)
            if asset_window is None or benchmark_window is None:
                continue
            entry_date, exit_date, asset_return = asset_window
            benchmark_entry, benchmark_exit, benchmark_return = benchmark_window
            if entry_date != benchmark_entry or exit_date != benchmark_exit:
                raise PolicyFactorResearchError("asset and benchmark entry calendars differ")
            output[horizon].append(
                {
                    "factor_name": FACTOR_NAME,
                    "event_date": event_date.strftime("%Y-%m-%d"),
                    "ths_code": code,
                    "factor_value": round(factor_value, 8),
                    "entry_date": entry_date.strftime("%Y-%m-%d"),
                    "exit_date": exit_date.strftime("%Y-%m-%d"),
                    "forward_return": round(asset_return, 8),
                    "benchmark_return": round(benchmark_return, 8),
                    "excess_return": round(asset_return - benchmark_return, 8),
                    "horizon": horizon,
                    "event_ids": list(row.get("event_ids") or []),
                    "doc_ids": list(row.get("doc_ids") or []),
                    "signal_availability_status": row.get("signal_availability_status", "missing"),
                    "research_only": True,
                }
            )
    return output


def _cross_section_results(
    factor_rows: Sequence[Mapping[str, Any]],
    closes: Mapping[str, pd.Series],
    benchmark: pd.Series,
    *,
    min_cross_section: int,
    min_periods: int,
) -> tuple[dict[int, dict[str, Any]], dict[int, list[dict[str, Any]]]]:
    factors = {
        (str(row["event_date"]), str(row["ths_code"])): float(row["factor_value"])
        for row in factor_rows
    }
    dates = sorted({str(row["event_date"]) for row in factor_rows})
    summaries: dict[int, dict[str, Any]] = {}
    period_results: dict[int, list[dict[str, Any]]] = {}
    for horizon in HORIZONS:
        periods: list[dict[str, Any]] = []
        invalid: Counter[str] = Counter()
        for date_text in dates:
            event_date = _parse_date(date_text)
            if event_date is None:
                invalid["invalid_event_date"] += 1
                continue
            values: list[float] = []
            returns: list[float] = []
            excess_returns: list[float] = []
            for code, series in sorted(closes.items()):
                window = _forward_window(series, event_date, horizon)
                benchmark_window = _forward_window(benchmark, event_date, horizon)
                if window is None or benchmark_window is None:
                    continue
                values.append(factors.get((date_text, code), 0.0))
                returns.append(window[2])
                excess_returns.append(window[2] - benchmark_window[2])
            active_count = sum(abs(value) > 1e-12 for value in values)
            if len(values) < min_cross_section or active_count < min_cross_section:
                reason = (
                    "insufficient_active_cross_section"
                    if active_count < min_cross_section
                    else "insufficient_cross_section"
                )
                invalid[reason] += 1
                periods.append(
                    {
                        "event_date": date_text,
                        "n_cross_section": len(values),
                        "n_active": active_count,
                        "ic": None,
                        "invalid_reason": reason,
                    }
                )
                continue
            ic = _spearman(values, excess_returns, min_obs=min_cross_section)
            if ic is None:
                invalid["constant_or_invalid_ic"] += 1
                periods.append(
                    {
                        "event_date": date_text,
                        "n_cross_section": len(values),
                        "n_active": active_count,
                        "ic": None,
                        "invalid_reason": "constant_or_invalid_ic",
                    }
                )
                continue
            periods.append(
                {
                    "event_date": date_text,
                    "n_cross_section": len(values),
                    "n_active": active_count,
                    "ic": round(ic, 8),
                    "invalid_reason": None,
                }
            )
        period_results[horizon] = periods
        result = _ic_summary(periods, min_periods, total_periods=len(dates))
        result["n_signal_dates"] = len(dates)
        result["n_return_compatible_signal_dates"] = sum(
            (
                (event_date := _parse_date(date_text)) is not None
                and _forward_window(benchmark, event_date, max(HORIZONS)) is not None
            )
            for date_text in dates
        )
        result["invalid_reason_counts"] = dict(sorted(invalid.items()))
        summaries[horizon] = result
    return summaries, period_results


def _pooled_results(
    observations: Mapping[int, Sequence[Mapping[str, Any]]],
    allowed_dates: Mapping[int, set[str]] | None = None,
) -> dict[int, dict[str, Any]]:
    result: dict[int, dict[str, Any]] = {}
    for horizon in HORIZONS:
        date_filter = None if allowed_dates is None else allowed_dates.get(horizon, set())
        rows = [
            row
            for row in observations[horizon]
            if date_filter is None or str(row["event_date"]) in date_filter
        ]
        factor = [float(row["factor_value"]) for row in rows]
        raw = [float(row["forward_return"]) for row in rows]
        excess = [float(row["excess_return"]) for row in rows]
        result[horizon] = {
            "n_observations": len(rows),
            "raw_return": _return_stats(raw),
            "excess_return": _return_stats(excess),
            "pooled_spearman_raw": _spearman(factor, raw, min_obs=5),
            "pooled_spearman_excess": _spearman(factor, excess, min_obs=5),
        }
    return result


def _independent_dates(
    signal_dates: Sequence[str],
    benchmark: pd.Series,
    horizon: int,
) -> tuple[list[str], dict[str, int]]:
    """Keep event windows whose entry/exit observations do not overlap."""

    kept: list[str] = []
    unavailable = 0
    overlap = 0
    last_exit = -1
    for date_text in sorted(set(signal_dates)):
        event_date = _parse_date(date_text)
        positions = None if event_date is None else _forward_positions(benchmark, event_date, horizon)
        if positions is None:
            unavailable += 1
            continue
        entry, exit_position = positions
        if entry <= last_exit:
            overlap += 1
            continue
        kept.append(date_text)
        last_exit = exit_position
    return kept, {
        "candidate_signal_dates": len(set(signal_dates)),
        "independent_signal_dates": len(kept),
        "unavailable_dates": unavailable,
        "overlap_excluded_dates": overlap,
    }


def _walk_forward_results(
    period_results: Mapping[int, Sequence[Mapping[str, Any]]],
    signal_dates: Sequence[str],
    min_periods: int,
) -> dict[str, Any]:
    splits = _split_dates(signal_dates)
    result: dict[str, Any] = {
        "method": "fixed formula; chronological 60/20/20 descriptive split",
        "parameter_fitting": False,
        "folds": {},
    }
    for fold, fold_dates in splits.items():
        fold_set = set(fold_dates)
        result["folds"][fold] = {
            "date_start": min(fold_dates) if fold_dates else None,
            "date_end": max(fold_dates) if fold_dates else None,
            "n_signal_dates": len(fold_dates),
            "horizons": {
                str(horizon): _ic_summary(
                    [row for row in period_results[horizon] if row["event_date"] in fold_set],
                    min_periods,
                    total_periods=len(fold_dates),
                )
                for horizon in HORIZONS
            },
        }
    return result


def run_research(
    events_path: Path,
    industry_dir: Path,
    output_dir: Path,
    *,
    industry_paths: Mapping[str, Path] | None = None,
    mode: str = "post_hoc",
    min_cross_section: int = 5,
    min_periods: int = 12,
    signal_mode: str = "event_impulse",
    decay_window: int = DEFAULT_DECAY_WINDOW,
    decay_half_life: float = DEFAULT_DECAY_HALF_LIFE,
) -> dict[str, Any]:
    if mode not in {"post_hoc", "formal"}:
        raise PolicyFactorResearchError(f"unsupported mode: {mode}")
    if signal_mode not in SIGNAL_MODES:
        raise PolicyFactorResearchError(f"unsupported signal mode: {signal_mode}")
    if min_cross_section < 3 or min_periods < 1:
        raise PolicyFactorResearchError("minimum observations must be positive and reasonable")
    if not _safe_output_dir(output_dir):
        raise PolicyFactorResearchError(
            f"output must be a policy_factor_research_* directory under tmp: {output_dir}"
        )

    events = _read_jsonl(events_path)
    impulse_rows, impulse_summary = build_factor_panel(events)
    mapped_codes = sorted({str(row["ths_code"]) for row in impulse_rows})
    closes = (
        _load_industry_files(sorted(industry_paths.items()))
        if industry_paths is not None
        else load_industry_closes(industry_dir)
    )
    missing = sorted(set(mapped_codes) - set(closes))
    if missing:
        raise PolicyFactorResearchError(f"mapped THS codes missing from industry data: {missing}")
    if not closes:
        raise PolicyFactorResearchError("no industry closes loaded")
    if signal_mode == "trailing_decay":
        factor_rows, factor_summary = build_decay_factor_panel(
            impulse_rows,
            closes,
            window=decay_window,
            half_life=decay_half_life,
        )
    else:
        factor_rows, factor_summary = impulse_rows, impulse_summary
    research_config = {
        "mode": mode,
        "signal_mode": signal_mode,
        "min_cross_section": int(min_cross_section),
        "min_periods": int(min_periods),
    }
    if signal_mode == "trailing_decay":
        research_config.update(
            {
                "decay_window": int(decay_window),
                "decay_half_life": float(decay_half_life),
            }
        )
    current_input_hashes = _research_input_hashes(
        events_path,
        industry_dir,
        industry_paths,
    )
    existing_manifest = output_dir / "manifest.json"
    if existing_manifest.is_file():
        try:
            prior = json.loads(existing_manifest.read_text(encoding="utf-8"))
            inputs = prior.get("inputs") or {}
            prior_hashes = {
                "events": str((inputs.get("events") or {}).get("sha256") or ""),
                "industry_files": {
                    str(item.get("code")): str(item.get("sha256") or "")
                    for item in inputs.get("industry_files") or []
                    if isinstance(item, Mapping)
                },
            }
            prior_config = prior.get("research_config") or {}
        except (OSError, json.JSONDecodeError) as exc:
            raise PolicyFactorResearchError(
                f"existing research manifest is unreadable: {existing_manifest}"
            ) from exc
        if prior_hashes != current_input_hashes or prior_config != research_config:
            raise PolicyFactorResearchError(
                "output directory contains a different input lineage or research config; "
                "choose a new output directory"
            )

    wide = pd.concat(closes.values(), axis=1).sort_index()
    daily_returns = wide.pct_change(fill_method=None)
    benchmark_returns = daily_returns.mean(axis=1, skipna=False).dropna()
    benchmark = pd.Series(index=wide.index, dtype=float)
    benchmark.iloc[0] = 1.0
    benchmark.iloc[1:] = (1.0 + benchmark_returns).cumprod().reindex(wide.index[1:])
    if benchmark.isna().any() or not np.isfinite(benchmark.to_numpy()).all():
        raise PolicyFactorResearchError("cannot construct complete equal-weight benchmark")

    availability = Counter(row["signal_availability_status"] for row in factor_rows)
    historical_signal_availability_proven = bool(factor_rows) and set(availability) == {
        "historical_timestamp"
    }
    if mode == "formal" and not historical_signal_availability_proven:
        raise PolicyFactorResearchError(
            "formal mode requires explicit historical signal availability; use post_hoc for retrospective records"
        )

    observations = _build_observations(factor_rows, closes, benchmark)
    cross_section, period_results = _cross_section_results(
        factor_rows,
        closes,
        benchmark,
        min_cross_section=min_cross_section,
        min_periods=min_periods,
    )
    pooled = _pooled_results(observations)
    signal_dates = sorted({str(row["event_date"]) for row in factor_rows})
    max_horizon = max(HORIZONS)
    return_compatible_dates = [
        date_text
        for date_text in signal_dates
        if (
            (event_date := _parse_date(date_text)) is not None
            and _forward_window(benchmark, event_date, max_horizon) is not None
        )
    ]
    walk_forward = _walk_forward_results(
        period_results,
        return_compatible_dates,
        min_periods,
    )
    compatible_dates = set(return_compatible_dates)
    factor_summary["return_compatible_factor_row_count"] = sum(
        row["event_date"] in compatible_dates for row in factor_rows
    )
    factor_summary["return_compatible_date_count"] = len(return_compatible_dates)
    independent_dates: dict[int, list[str]] = {}
    independence: dict[str, Any] = {}
    for horizon in HORIZONS:
        kept, counts = _independent_dates(return_compatible_dates, benchmark, horizon)
        independent_dates[horizon] = kept
        independent_periods = [
            row
            for row in period_results[horizon]
            if row["event_date"] in set(kept)
        ]
        independence[str(horizon)] = {
            **counts,
            "ic": _ic_summary(
                independent_periods,
                min_periods,
                total_periods=len(kept),
            ),
        }

    blockers = [
        "mapping_candidates_not_formally_approved",
        "official_evidence_not_approved",
        "return_source_not_approved",
        "backtest_credibility_gate_blocked",
    ]
    if not historical_signal_availability_proven:
        blockers.insert(0, "historical_signal_availability_not_proven")
    if any(not result["valid"] for result in cross_section.values()):
        blockers.append("insufficient_valid_cross_section_periods")
    if any(not item["ic"]["valid"] for item in independence.values()):
        blockers.append("insufficient_independent_event_windows")
    if any(result["sparse_signal"] for result in cross_section.values()):
        blockers.append("sparse_cross_section_signal")
    blockers.append("fund_level_factor_not_built")
    summary: dict[str, Any] = {
        "schema": "policy-factor-research-v1",
        "factor_name": FACTOR_NAME,
        "factor_version": FACTOR_VERSION,
        "research_mode": mode,
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "llm_calls": 0,
        "network_calls": 0,
        "inputs": {
            "events": str(events_path.resolve()),
            "industry_dir": (
                str(industry_dir.resolve()) if industry_paths is None else None
            ),
            "industry_source": "persistent_store" if industry_paths is not None else "local_directory",
            "industry_view_count": len(industry_paths) if industry_paths is not None else None,
        },
        "research_config": research_config,
        "construction_contract": {
            "signal": (
                "signed_strength_sum allocated equally across explicit candidate THS codes"
                if signal_mode == "event_impulse"
                else "equal-split event impulses carried by trading-day exponential decay"
            ),
            "event_date": "published_at/event_date date",
            "entry_rule": "first industry close strictly after event date",
            "return_horizons": list(HORIZONS),
            "benchmark": "equal-weight daily return across the complete local industry-index calendar",
            "excess_return": "asset forward return minus same-window equal-weight benchmark return",
            "ic": "per-event-date cross-sectional Spearman IC on excess returns",
            "availability": (
                "post_hoc mode is a published-date event-study proxy; "
                "snapshot.retrieved_at is never treated as historical availability"
            ),
            "signal_mode": signal_mode,
            "decay_window_trading_days": int(decay_window),
            "decay_half_life_trading_days": float(decay_half_life),
        },
        "factor_panel": factor_summary,
        "industry_return_data": {
            "loaded": True,
            "code_count": len(closes),
            "date_start": wide.index.min().strftime("%Y-%m-%d"),
            "date_end": wide.index.max().strftime("%Y-%m-%d"),
            "source_approval_status": "not_approved",
            "return_basis": "local_industry_close_research_only",
        },
        "signal_availability": {
            "status_counts": dict(sorted(availability.items())),
            "historical_signal_availability_proven": historical_signal_availability_proven,
        },
        "results": {
            "pooled_event_association": pooled,
            "independent_event_association": _pooled_results(
                observations,
                independent_dates,
            ),
            "cross_section_ic": {str(key): value for key, value in cross_section.items()},
            "independence_audit": independence,
            "walk_forward_descriptive": walk_forward,
        },
        "formal_status": {
            "candidate_computation_complete": True,
            "return_data_loaded": True,
            "formal_ic_oos_run": False,
            "factor_ready": False,
            "factor_registration": False,
            "selection_eligible": False,
            "eligibility_blockers": blockers,
        },
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    panel_path = output_dir / "policy_factor_panel.jsonl"
    observations_path = output_dir / "event_observations.jsonl"
    period_ic_path = output_dir / "cross_section_ic_periods.jsonl"
    summary_path = output_dir / "research_summary.json"
    manifest_path = output_dir / "manifest.json"
    industry_input_paths = (
        dict(industry_paths)
        if industry_paths is not None
        else {code: industry_dir / f"{code}.csv" for code in sorted(closes)}
    )
    _write_jsonl(panel_path, factor_rows)
    _write_jsonl(
        observations_path,
        [row for horizon in HORIZONS for row in observations[horizon]],
    )
    _write_jsonl(
        period_ic_path,
        [
            {"horizon": horizon, **row}
            for horizon in HORIZONS
            for row in period_results[horizon]
        ],
    )
    _write_json(summary_path, summary)
    manifest = {
        "artifact_type": "policy_factor_research_manifest",
        "artifact_version": "r01",
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "llm_calls": 0,
        "network_calls": 0,
        "factor_registration": False,
        "inputs": {
            "events": {
                "path": str(events_path.resolve()),
                "bytes": events_path.stat().st_size,
                "sha256": _sha256(events_path),
            },
            "industry_files": [
                {
                    "code": code,
                    "path": str(industry_input_paths[code].resolve()),
                    "bytes": industry_input_paths[code].stat().st_size,
                    "sha256": _sha256(industry_input_paths[code]),
                }
                for code in sorted(closes)
            ],
        },
        "outputs": {
            "factor_panel": {
                "path": str(panel_path.resolve()),
                "bytes": panel_path.stat().st_size,
                "sha256": _sha256(panel_path),
            },
            "event_observations": {
                "path": str(observations_path.resolve()),
                "bytes": observations_path.stat().st_size,
                "sha256": _sha256(observations_path),
            },
            "cross_section_ic_periods": {
                "path": str(period_ic_path.resolve()),
                "bytes": period_ic_path.stat().st_size,
                "sha256": _sha256(period_ic_path),
            },
            "summary": {
                "path": str(summary_path.resolve()),
                "bytes": summary_path.stat().st_size,
                "sha256": _sha256(summary_path),
            },
        },
        "summary": summary,
        "research_config": research_config,
    }
    _write_json(manifest_path, manifest)
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--events",
        type=Path,
        default=None,
        help="event panel path; default resolves the newest intact persisted view",
    )
    parser.add_argument("--store-root", type=Path, default=DEFAULT_STORE_ROOT)
    parser.add_argument("--industry-dir", type=Path, default=DEFAULT_INDUSTRY_DIR)
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--dataset-id", default=DEFAULT_POLICY_DATASET_ID)
    parser.add_argument(
        "--offline",
        action="store_true",
        help="require the event panel and complete industry input set from the persistent store",
    )
    parser.add_argument("--mode", choices=("post_hoc", "formal"), default="post_hoc")
    parser.add_argument("--signal-mode", choices=SIGNAL_MODES, default="event_impulse")
    parser.add_argument("--decay-window", type=int, default=DEFAULT_DECAY_WINDOW)
    parser.add_argument("--decay-half-life", type=float, default=DEFAULT_DECAY_HALF_LIFE)
    parser.add_argument("--min-cross-section", type=int, default=5)
    parser.add_argument("--min-periods", type=int, default=12)
    args = parser.parse_args(argv)
    try:
        if args.offline and args.events is not None:
            raise PolicyFactorResearchError(
                "--offline cannot be combined with --events"
            )
        events_path = args.events
        if events_path is None:
            persisted_events = latest_view_path(
                args.store_root,
                view_type=POLICY_PANEL_VIEW_TYPE,
                logical_name="policy.event_panel.events",
                dataset_id=args.dataset_id,
            )
            if persisted_events is None:
                if args.offline:
                    raise PolicyFactorResearchError(
                        "persistent policy event panel is missing"
                    )
                events_path = DEFAULT_EVENTS_FALLBACK
            else:
                events_path = persisted_events
        persisted_industry = latest_view_paths(
            args.store_root,
            view_type="industry_input",
            logical_prefix="industry.close.",
            dataset_id=args.dataset_id,
            require_complete=args.offline,
            require_common_round=True,
        )
        industry_paths = None
        if persisted_industry:
            industry_paths = {
                logical_name.rsplit(".", 1)[-1]: path
                for logical_name, path in persisted_industry.items()
            }
            if len(industry_paths) != 90:
                raise PolicyFactorResearchError(
                    f"persisted industry input set is incomplete: {len(industry_paths)} files; expected 90"
                )
        elif args.offline:
            raise PolicyFactorResearchError(
                "persistent industry input set is missing"
            )
        output_dir = args.output_dir
        research_config = {
            "mode": args.mode,
            "signal_mode": args.signal_mode,
            "min_cross_section": int(args.min_cross_section),
            "min_periods": int(args.min_periods),
        }
        if args.signal_mode == "trailing_decay":
            research_config.update(
                {
                    "decay_window": int(args.decay_window),
                    "decay_half_life": float(args.decay_half_life),
                }
            )
        if output_dir is None:
            output_dir = _default_output_dir(
                DEFAULT_OUTPUT_DIR,
                _research_input_hashes(events_path, args.industry_dir, industry_paths),
                research_config,
            )
        manifest = run_research(
            events_path,
            args.industry_dir,
            output_dir,
            industry_paths=industry_paths,
            mode=args.mode,
            min_cross_section=args.min_cross_section,
            min_periods=args.min_periods,
            signal_mode=args.signal_mode,
            decay_window=args.decay_window,
            decay_half_life=args.decay_half_life,
        )
    except (OSError, LocalResearchStoreError, PolicyFactorResearchError) as exc:
        print(f"policy factor research blocked: {exc}")
        return 2
    summary = manifest["summary"]
    panel = summary["factor_panel"]
    print(
        "policy factor research v1: "
        f"rows={panel['factor_row_count']}, dates={panel['factor_date_count']}, "
        f"codes={panel['mapped_ths_code_count']}, mode={summary['research_mode']}, output={output_dir}, "
        f"signal_mode={summary['research_config'].get('signal_mode', 'event_impulse')}, "
        "factor_ready=false, formal_ic_oos_run=false, research_only=true, "
        "llm_calls=0, network_calls=0"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
