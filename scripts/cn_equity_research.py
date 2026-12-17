"""Exploratory Shanghai/Shenzhen A-share factor and IC research on a local panel."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from core.backtest.contract import validate_result_gate
from core.backtest.lookahead import audit_lookahead
from core.backtest.replay import sha256_file


CN = "Asia/Shanghai"
FACTORS = (
    "rev_20d",
    "vol_20d",
    "amp_20d",
    "turn_20d",
    "illiq_20d",
    "pv_corr_20d",
)
HORIZONS = (5, 20)
CACHE_VERSION = 1
BUFFER_SESSIONS = 125
FUTURE_SESSIONS = 25
LOOKAHEAD_TARGETS = (
    "2018-09-28",
    "2020-08-21",
    "2020-08-24",
    "2022-04-26",
    "2024-02-05",
    "2025-04-07",
    "2026-06-30",
)
READ_COLUMNS = (
    "trade_date",
    "available_at",
    "ticker",
    "raw_open",
    "raw_high",
    "raw_low",
    "raw_close",
    "raw_preclose",
    "adj_factor",
    "volume",
    "amount",
    "turn",
    "float_mkt_cap",
    "is_st",
    "is_suspended",
    "list_days",
    "is_open_limit_up",
    "is_open_limit_down",
)
BOOLEAN_COLUMNS = ("is_st", "is_suspended", "is_open_limit_up", "is_open_limit_down")


@contextmanager
def _atomic_path(destination: Path):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=destination.parent, prefix=".writing-", delete=False
    ) as handle:
        temporary = Path(handle.name)
    try:
        yield temporary
        with temporary.open("rb+") as handle:
            os.fsync(handle.fileno())
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def write_json(path: Path, payload: dict[str, Any]) -> None:
    with _atomic_path(path) as temporary:
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
            encoding="utf-8",
        )


def write_csv(path: Path, frame: pd.DataFrame) -> None:
    with _atomic_path(path) as temporary:
        frame.to_csv(temporary, index=False, lineterminator="\n")


def _finite(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _json_value(value: Any) -> Any:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()
    if isinstance(value, (np.bool_, bool)):
        return bool(value)
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        return _finite(value)
    if isinstance(value, (int, str)):
        return value
    if hasattr(value, "isoformat"):
        return value.isoformat()
    raise TypeError(f"not JSON serializable: {type(value).__name__}")


def normalize_panel(frame: pd.DataFrame) -> pd.DataFrame:
    missing = sorted(set(READ_COLUMNS).difference(frame.columns))
    if missing:
        raise ValueError(f"panel is missing columns: {missing}")
    normalized = frame[list(READ_COLUMNS)].copy()
    normalized["trade_date"] = pd.to_datetime(
        normalized["trade_date"], errors="raise"
    ).dt.normalize()
    normalized["available_at"] = pd.to_datetime(
        normalized["available_at"], utc=True, errors="raise"
    ).dt.tz_convert(CN)
    numeric = [
        "raw_open",
        "raw_high",
        "raw_low",
        "raw_close",
        "raw_preclose",
        "adj_factor",
        "volume",
        "amount",
        "turn",
        "float_mkt_cap",
        "list_days",
    ]
    for column in numeric:
        normalized[column] = pd.to_numeric(normalized[column], errors="coerce")
    for column in BOOLEAN_COLUMNS:
        normalized[column] = normalized[column].astype("boolean")
    if normalized.duplicated(["ticker", "trade_date"]).any():
        raise ValueError("panel has duplicate ticker/trade_date rows")
    return normalized.sort_values(["ticker", "trade_date"], kind="stable").reset_index(
        drop=True
    )


def load_panel(root: Path) -> tuple[pd.DataFrame, dict[str, Any], str]:
    manifest_path = root / "manifest_panel.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    shards = manifest.get("shards", {})
    if not shards:
        raise ValueError("panel manifest has no shards")
    frames = []
    for relative, record in sorted(shards.items()):
        path = root / relative
        if not path.is_file():
            raise FileNotFoundError(path)
        if sha256_file(path) != record.get("sha256"):
            raise ValueError(f"panel shard hash mismatch: {relative}")
        table = pq.read_table(path, columns=list(READ_COLUMNS))
        frames.append(table.to_pandas())
    return (
        pd.concat(frames, ignore_index=True),
        manifest,
        sha256_file(manifest_path),
    )


def load_manifest(root: Path) -> tuple[dict[str, Any], str]:
    manifest_path = root / "manifest_panel.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(manifest_path)
    return (
        json.loads(manifest_path.read_text(encoding="utf-8")),
        sha256_file(manifest_path),
    )


def _file_identity(path: Path) -> dict[str, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}


def _research_cache_key(panel_manifest_sha256: str, minimum_cross_section: int) -> str:
    code_sha = sha256_file(Path(__file__))
    payload = json.dumps(
        {
            "cache_version": CACHE_VERSION,
            "panel_manifest_sha256": panel_manifest_sha256,
            "minimum_cross_section": minimum_cross_section,
            "code_sha256": code_sha,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def _load_research_cache(
    destination: Path,
    key: str,
) -> pd.DataFrame | None:
    cache_dir = destination / "cache"
    frame_path = cache_dir / "research_frame.parquet"
    meta_path = cache_dir / "research_frame.meta.json"
    if not frame_path.is_file() or not meta_path.is_file():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if meta.get("key") != key or meta.get("frame_sha256") != sha256_file(frame_path):
        return None
    return pd.read_parquet(frame_path)


def _write_research_cache(
    destination: Path,
    key: str,
    research: pd.DataFrame,
) -> None:
    cache_dir = destination / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    frame_path = cache_dir / "research_frame.parquet"
    with _atomic_path(frame_path) as temporary:
        research.to_parquet(temporary, index=False, compression="zstd")
    write_json(
        cache_dir / "research_frame.meta.json",
        {
            "key": key,
            "frame_sha256": sha256_file(frame_path),
            "rows": len(research),
            "cache_version": CACHE_VERSION,
        },
    )


def move_cache_to_trash(destination: Path) -> Path | None:
    cache_dir = destination / "cache"
    if not cache_dir.exists():
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = destination / "cache_trash" / stamp
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(cache_dir), str(target))
    return target


def _artifact_key(name: str, payload: dict[str, Any]) -> str:
    material = json.dumps(
        {
            "name": name,
            "cache_version": CACHE_VERSION,
            "code_sha256": sha256_file(Path(__file__)),
            **payload,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(material.encode()).hexdigest()


def _artifact_cache_hit(
    destination: Path,
    name: str,
    key: str,
    artifacts: tuple[Path, ...],
) -> bool:
    meta_path = destination / "cache" / f"{name}.meta.json"
    if not meta_path.is_file() or any(not path.is_file() for path in artifacts):
        return False
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    hashes = meta.get("artifact_sha256", {})
    return meta.get("key") == key and all(
        hashes.get(path.name) == sha256_file(path) for path in artifacts
    )


def _write_artifact_meta(
    destination: Path,
    name: str,
    key: str,
    artifacts: tuple[Path, ...],
) -> None:
    cache_dir = destination / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    write_json(
        cache_dir / f"{name}.meta.json",
        {
            "key": key,
            "artifact_sha256": {path.name: sha256_file(path) for path in artifacts},
            "cache_version": CACHE_VERSION,
        },
    )


def _result_cache_key(
    panel_manifest_sha256: str,
    minimum_cross_section: int,
    lookahead_count: int,
) -> str:
    return _artifact_key(
        "result",
        {
            "panel_manifest_sha256": panel_manifest_sha256,
            "minimum_cross_section": minimum_cross_section,
            "lookahead_count": lookahead_count,
        },
    )


def _result_artifacts(
    root: Path,
    destination: Path,
    manifest: dict[str, Any],
) -> dict[str, Path]:
    return {
        "manifest_panel.json": root / "manifest_panel.json",
        **{
            relative: root / relative for relative in sorted(manifest.get("shards", {}))
        },
        "result.json": destination / "result.json",
        "metrics.json": destination / "metrics.json",
        "period_ic.csv": destination / "period_ic.csv",
        "lookahead.json": destination / "lookahead.json",
        "summary.md": destination / "summary.md",
    }


def _load_result_cache(
    root: Path,
    destination: Path,
    manifest: dict[str, Any],
    panel_manifest_sha256: str,
    key: str,
) -> dict[str, Any] | None:
    cache_meta = destination / "cache" / "result.meta.json"
    if not cache_meta.is_file():
        return None
    try:
        meta = json.loads(cache_meta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if (
        meta.get("key") != key
        or meta.get("panel_manifest_sha256") != panel_manifest_sha256
    ):
        return None
    tracked = _result_artifacts(root, destination, manifest)
    expected = meta.get("files", {})
    if any(
        expected.get(relative) != _file_identity(path)
        for relative, path in tracked.items()
    ):
        return None
    return json.loads((destination / "result.json").read_text(encoding="utf-8"))


def _write_result_cache_meta(
    root: Path,
    destination: Path,
    manifest: dict[str, Any],
    panel_manifest_sha256: str,
    key: str,
) -> None:
    tracked = _result_artifacts(root, destination, manifest)
    write_json(
        destination / "cache" / "result.meta.json",
        {
            "key": key,
            "panel_manifest_sha256": panel_manifest_sha256,
            "files": {
                relative: _file_identity(path) for relative, path in tracked.items()
            },
            "cache_version": CACHE_VERSION,
        },
    )


def _spearman(left: pd.Series, right: pd.Series) -> float | None:
    if len(left) < 3:
        return None
    left_rank = left.rank(method="average")
    right_rank = right.rank(method="average")
    if left_rank.nunique() < 2 or right_rank.nunique() < 2:
        return None
    value = left_rank.corr(right_rank)
    return _finite(value)


def _winsorize(values: np.ndarray) -> np.ndarray:
    center = float(np.median(values))
    mad = float(np.median(np.abs(values - center)))
    if mad <= 0:
        return values
    scale = 1.4826 * mad
    return np.clip(values, center - 5 * scale, center + 5 * scale)


def _neutralize(values: np.ndarray, caps: np.ndarray) -> np.ndarray:
    log_cap = np.log(caps)
    design = np.column_stack([np.ones(len(values)), log_cap])
    coefficients, *_ = np.linalg.lstsq(design, values, rcond=None)
    return values - design @ coefficients


def _zscore(values: np.ndarray) -> np.ndarray:
    std = float(values.std(ddof=0))
    if not math.isfinite(std) or std <= 1e-15:
        return np.zeros(len(values), dtype=float)
    return (values - float(values.mean())) / std


def clean_cross_sections(frame: pd.DataFrame, minimum: int) -> pd.DataFrame:
    if minimum < 3:
        raise ValueError("minimum cross-section size must be at least 3")
    cleaned = frame.copy()
    for factor in FACTORS:
        cleaned[factor] = np.nan
    for indices in frame.groupby("trade_date", sort=False).groups.values():
        section = frame.loc[indices]
        cap = section["float_mkt_cap"]
        for factor in FACTORS:
            valid = np.isfinite(section[f"{factor}_raw"]) & np.isfinite(cap) & cap.gt(0)
            selected = section.loc[valid]
            if len(selected) < minimum:
                continue
            values = _winsorize(selected[f"{factor}_raw"].to_numpy(dtype=float))
            values = _neutralize(
                values, selected["float_mkt_cap"].to_numpy(dtype=float)
            )
            cleaned.loc[selected.index, factor] = _zscore(values)
    return cleaned


def compute_research_frame(
    panel: pd.DataFrame,
    *,
    minimum_cross_section: int = 30,
) -> pd.DataFrame:
    frame = normalize_panel(panel)
    frame["hfq_open"] = frame["raw_open"] * frame["adj_factor"]
    frame["hfq_close"] = frame["raw_close"] * frame["adj_factor"]
    groups = frame.groupby("ticker", sort=False)
    frame["next_open"] = groups["hfq_open"].shift(-1)
    frame["next_suspended"] = groups["is_suspended"].shift(-1)
    frame["next_open_limit_up"] = groups["is_open_limit_up"].shift(-1)
    buyable = (
        frame["next_open"].gt(0)
        & ~frame["next_suspended"].fillna(True)
        & ~frame["next_open_limit_up"].fillna(True)
    )
    frame["buyable_t1"] = buyable.astype(bool)
    for horizon in HORIZONS:
        exit_open = groups["hfq_open"].shift(-(horizon + 1))
        exit_suspended = groups["is_suspended"].shift(-(horizon + 1))
        exit_limit_down = groups["is_open_limit_down"].shift(-(horizon + 1))
        sellable = (
            exit_open.gt(0)
            & ~exit_suspended.fillna(True)
            & ~exit_limit_down.fillna(True)
        )
        frame[f"forward_ret_{horizon}"] = exit_open.div(frame["next_open"]) - 1
        frame[f"sellable_t1_h{horizon}"] = sellable.astype(bool)
        frame[f"tradable_h{horizon}"] = (
            frame["buyable_t1"] & sellable & frame[f"forward_ret_{horizon}"].notna()
        )

    traded = (
        ~frame["is_suspended"].fillna(True)
        & frame["amount"].gt(0)
        & frame["raw_close"].gt(0)
        & frame["hfq_close"].gt(0)
    )
    work = frame.loc[traded].copy()
    parts = []
    for _, group in work.groupby("ticker", sort=False):
        group = group.sort_values("trade_date", kind="stable").copy()
        close = group["hfq_close"]
        returns = close.pct_change(fill_method=None)
        amplitude = (
            (group["raw_high"] - group["raw_low"])
            .div(group["raw_preclose"])
            .replace([np.inf, -np.inf], np.nan)
        )
        illiquidity = (
            returns.abs().div(group["amount"]).replace([np.inf, -np.inf], np.nan)
        )
        group["rev_20d_raw"] = -(close.div(close.shift(20)) - 1)
        group["vol_20d_raw"] = -returns.rolling(20, min_periods=20).std(ddof=0)
        group["amp_20d_raw"] = -amplitude.rolling(20, min_periods=20).mean()
        mean_turn = group["turn"].rolling(20, min_periods=20).mean()
        group["turn_20d_raw"] = -np.log(mean_turn + 1e-6)
        group["illiq_20d_raw"] = np.log(
            illiquidity.rolling(20, min_periods=20).mean() + 1e-12
        )
        log_volume = np.log(group["volume"] + 1)
        group["pv_corr_20d_raw"] = -close.rolling(20, min_periods=20).corr(log_volume)
        parts.append(group)
    if not parts:
        raise ValueError("panel has no traded observations")
    result = pd.concat(parts, ignore_index=True)
    eligible = (
        ~result["is_st"].fillna(True)
        & ~result["is_suspended"].fillna(True)
        & result["list_days"].ge(60)
        & result["amount"].gt(0)
    )
    result = result.loc[eligible].copy()
    result = clean_cross_sections(result, minimum_cross_section)
    result["smallest_cap_20pct"] = (
        result.groupby("trade_date", sort=False)["float_mkt_cap"]
        .rank(method="first", pct=True)
        .le(0.2)
    )
    for factor in FACTORS:
        selected = (
            result.groupby("trade_date", sort=False)[factor]
            .rank(method="average", pct=True)
            .gt(0.9)
            & result[factor].notna()
        )
        result[f"selected_{factor}"] = selected.astype(bool)
    return result.sort_values(["trade_date", "ticker"], kind="stable").reset_index(
        drop=True
    )


def _build_period_rows(
    research: pd.DataFrame,
    *,
    minimum: int,
) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for factor in FACTORS:
        for horizon in HORIZONS:
            return_column = f"forward_ret_{horizon}"
            tradable_column = f"tradable_h{horizon}"
            base_mask = research[factor].notna() & research[return_column].notna()
            masks = {
                "all": base_mask,
                "drop_small_cap": base_mask & ~research["smallest_cap_20pct"],
                "tradable": base_mask & research[tradable_column],
                "tradable_drop_small_cap": (
                    base_mask
                    & research[tradable_column]
                    & ~research["smallest_cap_20pct"]
                ),
            }
            for variant, mask in masks.items():
                sample = research.loc[
                    mask, ["trade_date", factor, return_column]
                ].copy()
                if sample.empty:
                    continue
                grouped = sample.groupby("trade_date", sort=True)
                counts = grouped.size()
                ranks = (
                    sample[[factor, return_column]]
                    .groupby(sample["trade_date"], sort=False)
                    .rank(method="average")
                )
                sample["_x"] = ranks[factor]
                sample["_y"] = ranks[return_column]
                sample["_xx"] = sample["_x"] * sample["_x"]
                sample["_yy"] = sample["_y"] * sample["_y"]
                sample["_xy"] = sample["_x"] * sample["_y"]
                aggregates = sample.groupby("trade_date", sort=True)[
                    ["_x", "_y", "_xx", "_yy", "_xy"]
                ].sum()
                numerator = (
                    aggregates["_xy"] - aggregates["_x"] * aggregates["_y"] / counts
                )
                denominator_x = aggregates["_xx"] - aggregates["_x"] ** 2 / counts
                denominator_y = aggregates["_yy"] - aggregates["_y"] ** 2 / counts
                denominator = np.sqrt(
                    denominator_x.clip(lower=0) * denominator_y.clip(lower=0)
                )
                ic = numerator.div(denominator).where(denominator > 1e-15)
                valid = counts.ge(minimum) & ic.notna()
                if not valid.any():
                    continue

                rank_first = sample.groupby("trade_date", sort=False)[factor].rank(
                    method="first"
                )
                sample["_bucket"] = np.minimum(
                    ((rank_first - 1) * 10 / sample["trade_date"].map(counts))
                    .fillna(0)
                    .astype(int),
                    9,
                )
                decile_means = sample.groupby(["trade_date", "_bucket"], sort=True)[
                    return_column
                ].mean()
                deciles_by_date = {
                    trade_date: [
                        decile_means.get((trade_date, bucket), np.nan)
                        for bucket in range(10)
                    ]
                    for trade_date in counts.loc[valid].index
                }
                for trade_date, value in ic.loc[valid].items():
                    rows.append(
                        {
                            "trade_date": trade_date,
                            "factor": factor,
                            "horizon": horizon,
                            "variant": variant,
                            "n": int(counts.loc[trade_date]),
                            "ic": _finite(value),
                            "deciles": deciles_by_date[trade_date],
                        }
                    )
    return pd.DataFrame(rows)


def _series_summary(
    values: pd.Series, horizon: int, deciles: list[list[float]]
) -> dict:
    finite = values.dropna().astype(float)
    mean = _finite(finite.mean()) if len(finite) else None
    std = _finite(finite.std(ddof=1)) if len(finite) > 1 else None
    icir = (
        _finite(mean / std)
        if mean is not None and std is not None and std > 1e-15
        else None
    )
    non_overlap = finite.iloc[::horizon]
    non_overlap_mean = _finite(non_overlap.mean()) if len(non_overlap) else None
    non_overlap_std = _finite(non_overlap.std(ddof=1)) if len(non_overlap) > 1 else None
    non_overlap_icir = (
        _finite(non_overlap_mean / non_overlap_std)
        if non_overlap_mean is not None
        and non_overlap_std is not None
        and non_overlap_std > 1e-15
        else None
    )
    decile_frame = pd.DataFrame(deciles)
    decile_means = (
        decile_frame.mean(axis=0).tolist()
        if not decile_frame.empty and decile_frame.shape[1] == 10
        else []
    )
    monotonicity = (
        _spearman(
            pd.Series(range(1, 11)),
            pd.Series(decile_means),
        )
        if len(decile_means) == 10
        else None
    )
    return {
        "n_periods": int(len(finite)),
        "mean_ic": mean,
        "ic_std": std,
        "icir": icir,
        "win_rate": _finite(finite.gt(0).mean()) if len(finite) else None,
        "non_overlap_n_periods": int(len(non_overlap)),
        "non_overlap_mean_ic": non_overlap_mean,
        "non_overlap_icir": non_overlap_icir,
        "decile_mean_returns": decile_means,
        "decile_monotonicity": monotonicity,
    }


def compute_metrics(
    research: pd.DataFrame,
    *,
    minimum: int,
    panel_manifest_sha256: str,
) -> tuple[dict[str, Any], pd.DataFrame]:
    periods = _build_period_rows(research, minimum=minimum)
    if periods.empty:
        period_output = pd.DataFrame(
            columns=["trade_date", "factor", "horizon", "variant", "n", "ic"]
        )
    else:
        period_output = periods.drop(columns="deciles").copy()
        period_output["trade_date"] = period_output["trade_date"].dt.strftime(
            "%Y-%m-%d"
        )
    results = []
    for (factor, horizon, variant), group in periods.groupby(
        ["factor", "horizon", "variant"], sort=True
    ):
        group = group.sort_values("trade_date")
        summary = _series_summary(group["ic"], int(horizon), group["deciles"].tolist())
        summary.update(
            {
                "factor": factor,
                "horizon": int(horizon),
                "variant": variant,
                "total_samples": int(group["n"].sum()),
                "mean_samples": _finite(group["n"].mean()),
                "min_samples": int(group["n"].min()),
                "max_samples": int(group["n"].max()),
            }
        )
        results.append(summary)
    metrics = {
        "research_only": True,
        "exploratory_results": True,
        "panel_manifest_sha256": panel_manifest_sha256,
        "method": {
            "factor_windows": "20 traded observations",
            "winsorization": "median +/- 5 * 1.4826 * MAD",
            "neutralization": "OLS residual on ln(float_mkt_cap)",
            "standardization": "cross-sectional population z-score",
            "universe": "T non-ST, non-suspended, list_days>=60, amount>0",
            "minimum_cross_section": minimum,
            "size_exclusion": "smallest 20% float market cap",
            "forward_return": "hfq_open[t+1+h] / hfq_open[t+1] - 1",
            "ic": "cross-sectional Spearman rank IC",
            "non_overlap_sampling": "every h-th decision date",
        },
        "coverage": {
            "rows": int(len(research)),
            "dates": int(research["trade_date"].nunique()),
            "tickers": int(research["ticker"].nunique()),
            "start": research["trade_date"].min().date().isoformat(),
            "end": research["trade_date"].max().date().isoformat(),
        },
        "results": results,
    }
    return metrics, period_output


def _pick_cutoff_dates(
    research: pd.DataFrame,
    count: int,
) -> list[pd.Timestamp]:
    available = pd.DatetimeIndex(
        sorted(research["trade_date"].drop_duplicates().tolist())
    )
    selected: list[pd.Timestamp] = []
    for target in LOOKAHEAD_TARGETS:
        if not len(available):
            break
        stamp = pd.Timestamp(target)
        index = available.get_indexer([stamp], method="nearest")[0]
        candidate = available[index]
        if candidate not in selected:
            selected.append(candidate)
        if len(selected) == count:
            break
    return selected


def _records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    columns = [
        "trade_date",
        "available_at",
        "ticker",
        *[
            column
            for column in READ_COLUMNS
            if column not in {"trade_date", "available_at", "ticker"}
        ],
    ]
    return [
        {key: _json_value(value) for key, value in row.items()}
        for row in frame[columns].to_dict("records")
    ]


def _replay_pipeline(minimum: int):
    def pipeline(rows: list[dict[str, Any]], context: dict[str, Any]) -> dict:
        cutoff = pd.Timestamp(next(iter(context["assets_by_time"])))
        frame = pd.DataFrame(rows)
        frame["available_at"] = pd.to_datetime(frame["available_at"], utc=True)
        visible = frame[frame["available_at"] <= cutoff]
        research = compute_research_frame(
            visible, minimum_cross_section=int(context["parameters"]["minimum"])
        )
        current = research[
            research["trade_date"].eq(cutoff.tz_convert(None).normalize())
        ]
        factors: dict[tuple[str, datetime], dict[str, Any]] = {}
        signals: dict[tuple[str, datetime], dict[str, Any]] = {}
        for row in current.to_dict("records"):
            key = (row["ticker"], cutoff.to_pydatetime())
            factors[key] = {factor: _finite(row[factor]) for factor in FACTORS}
            signals[key] = {
                f"selected_{factor}": bool(row[f"selected_{factor}"])
                if pd.notna(row[f"selected_{factor}"])
                else None
                for factor in FACTORS
            }
        return {"factor": factors, "signal": signals}

    return pipeline


def run_lookahead(
    panel: pd.DataFrame,
    research: pd.DataFrame,
    *,
    minimum: int,
    count: int,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    panel = normalize_panel(panel)
    calendar = pd.DatetimeIndex(sorted(panel["trade_date"].drop_duplicates().tolist()))
    cutoff_dates = _pick_cutoff_dates(research, count)
    audits = []
    for cutoff_date in cutoff_dates:
        calendar_index = calendar.get_loc(cutoff_date)
        start_index = max(0, calendar_index - BUFFER_SESSIONS)
        end_index = min(len(calendar) - 1, calendar_index + FUTURE_SESSIONS)
        window_start = calendar[start_index]
        window_end = calendar[end_index]
        full_assets = research.loc[
            research["trade_date"].eq(cutoff_date), "ticker"
        ].drop_duplicates()
        if len(full_assets) < minimum:
            audits.append(
                {
                    "decision_at": pd.Timestamp(
                        f"{cutoff_date.date()} 16:00:00", tz=CN
                    ).isoformat(),
                    "status": "not_evaluable",
                    "reason": f"full-panel assets={len(full_assets)} below minimum={minimum}",
                }
            )
            continue
        sliced = panel[
            panel["ticker"].isin(full_assets)
            & panel["trade_date"].between(window_start, window_end)
        ]
        cutoff = pd.Timestamp(f"{cutoff_date.date()} 16:00:00", tz=CN)
        visible = sliced[sliced["available_at"] <= cutoff]
        prefix_research = compute_research_frame(visible, minimum_cross_section=minimum)
        assets = sorted(
            prefix_research.loc[
                prefix_research["trade_date"].eq(cutoff_date)
                & prefix_research[list(FACTORS)].notna().any(axis=1),
                "ticker",
            ].tolist()
        )
        if len(assets) < minimum:
            audits.append(
                {
                    "decision_at": cutoff.isoformat(),
                    "status": "not_evaluable",
                    "reason": f"assets={len(assets)} below minimum={minimum}",
                }
            )
            continue
        window = sliced[sliced["ticker"].isin(assets)]
        rows = _records(window)
        warmup_start = min(
            pd.Timestamp(row["available_at"]) for row in rows
        ).to_pydatetime()
        result = audit_lookahead(
            rows,
            _replay_pipeline(minimum),
            assets_by_time={cutoff.to_pydatetime(): assets},
            warmup_start=warmup_start,
            exact_columns=[f"selected_{factor}" for factor in FACTORS],
            parameters={"minimum": minimum},
            seed=0,
            atol=1e-10,
        )
        inner = result.get("cutoffs", [{}])[0]
        for key in (
            "rows_available",
            "assets_evaluated",
            "missing_assets",
            "unexpected_assets",
            "first_difference",
            "signal_flip",
        ):
            result[key] = inner.get(key)
        result["decision_at"] = cutoff.isoformat()
        result["assets"] = len(assets)
        audits.append(result)
    passing = len(audits) >= 5 and all(item.get("status") == "pass" for item in audits)
    return (
        {
            "status": "pass" if passing else "fail",
            "required_passes": 5,
            "evaluated_cutoffs": len(audits),
            "atol": 1e-10,
            "cutoffs": audits,
        },
        audits,
    )


def _summary_markdown(
    metrics: dict[str, Any],
    lookahead: dict[str, Any],
    manifest: dict[str, Any],
) -> str:
    rows = [
        "# Shanghai/Shenzhen A-share exploratory factor summary",
        "",
        "Research only. This report does not unlock the project Gate or production.",
        "",
        f"- Panel: {manifest.get('start')} to {manifest.get('end')}",
        f"- Coverage: {manifest.get('coverage_scope', manifest.get('scope'))}",
        f"- Tickers: {metrics['coverage']['tickers']}",
        f"- Dates: {metrics['coverage']['dates']}",
        f"- Lookahead: {lookahead['status']} ({lookahead['evaluated_cutoffs']} cutoffs)",
        "",
        "| Factor | H | Variant | Mean IC | ICIR | Win rate | N | Mean names |",
        "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for result in metrics["results"]:
        rows.append(
            "| {factor} | {horizon} | {variant} | {mean} | {icir} | {win} | {n} | {names} |".format(
                factor=result["factor"],
                horizon=result["horizon"],
                variant=result["variant"],
                mean="N/A" if result["mean_ic"] is None else f"{result['mean_ic']:.4f}",
                icir="N/A" if result["icir"] is None else f"{result['icir']:.4f}",
                win="N/A"
                if result["win_rate"] is None
                else f"{result['win_rate']:.2%}",
                n=result["n_periods"],
                names="N/A"
                if result["mean_samples"] is None
                else f"{result['mean_samples']:.1f}",
            )
        )
    rows.extend(
        [
            "",
            "Credibility remains blocked because historical PIT industry neutralization,",
            "portfolio-level costs, and multiple-testing correction are not implemented.",
            "BaoStock 0.9.4 does not support Beijing Stock Exchange codes; BSE coverage is absent.",
            "",
        ]
    )
    return "\n".join(rows)


def run(
    root: Path,
    *,
    output: Path | None = None,
    minimum_cross_section: int = 30,
    lookahead_count: int = 7,
    use_cache: bool = True,
    refresh_cache: bool = False,
) -> dict[str, Any]:
    destination = output or (root / "exploratory_results")
    destination.mkdir(parents=True, exist_ok=True)
    manifest, panel_hash = load_manifest(root)
    result_key = _result_cache_key(
        panel_hash,
        minimum_cross_section,
        lookahead_count,
    )
    if use_cache and not refresh_cache:
        cached_result = _load_result_cache(
            root,
            destination,
            manifest,
            panel_hash,
            result_key,
        )
        if cached_result is not None:
            cached_result["cache"] = {
                "enabled": True,
                "result": "hit",
                "research_frame": "hit",
                "metrics": "hit",
                "lookahead": "hit",
            }
            return cached_result
    panel, manifest, panel_hash = load_panel(root)
    cache_key = _research_cache_key(panel_hash, minimum_cross_section)
    cached_research = (
        None
        if not use_cache or refresh_cache
        else _load_research_cache(destination, cache_key)
    )
    research = cached_research
    if research is None:
        research = compute_research_frame(
            panel, minimum_cross_section=minimum_cross_section
        )
        if use_cache:
            _write_research_cache(destination, cache_key, research)
    metrics_path = destination / "metrics.json"
    periods_path = destination / "period_ic.csv"
    lookahead_path = destination / "lookahead.json"
    summary_path = destination / "summary.md"
    research_cache_path = destination / "cache" / "research_frame.parquet"
    research_sha = (
        sha256_file(research_cache_path) if research_cache_path.is_file() else None
    )
    metrics_key = (
        _artifact_key(
            "metrics",
            {
                "research_frame_sha256": research_sha,
                "minimum_cross_section": minimum_cross_section,
            },
        )
        if use_cache and research_sha is not None
        else None
    )
    metrics_hit = bool(
        metrics_key
        and not refresh_cache
        and _artifact_cache_hit(
            destination,
            "metrics",
            metrics_key,
            (metrics_path, periods_path),
        )
    )
    if metrics_hit:
        metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
        periods = pd.read_csv(periods_path)
    else:
        metrics, periods = compute_metrics(
            research,
            minimum=minimum_cross_section,
            panel_manifest_sha256=panel_hash,
        )

    lookahead_key = (
        _artifact_key(
            "lookahead",
            {
                "panel_manifest_sha256": panel_hash,
                "minimum_cross_section": minimum_cross_section,
                "cutoffs": lookahead_count,
            },
        )
        if use_cache
        else None
    )
    lookahead_hit = bool(
        lookahead_key
        and not refresh_cache
        and _artifact_cache_hit(
            destination,
            "lookahead",
            lookahead_key,
            (lookahead_path,),
        )
    )
    if lookahead_hit:
        lookahead = json.loads(lookahead_path.read_text(encoding="utf-8"))
    else:
        lookahead, _ = run_lookahead(
            panel,
            research,
            minimum=minimum_cross_section,
            count=lookahead_count,
        )

    if not metrics_hit:
        write_json(metrics_path, metrics)
        write_csv(periods_path, periods)
        if metrics_key:
            _write_artifact_meta(
                destination,
                "metrics",
                metrics_key,
                (metrics_path, periods_path),
            )
    if not lookahead_hit:
        write_json(lookahead_path, lookahead)
        if lookahead_key:
            _write_artifact_meta(
                destination,
                "lookahead",
                lookahead_key,
                (lookahead_path,),
            )
    summary = _summary_markdown(metrics, lookahead, manifest)
    with _atomic_path(summary_path) as temporary:
        temporary.write_text(summary, encoding="utf-8", newline="\n")

    gate = validate_result_gate(
        {
            "calculation": {
                "status": "pass" if metrics["results"] else "fail",
                "ref": f"metrics.json#{sha256_file(metrics_path)}",
                **({} if metrics["results"] else {"reason": "no_finite_ic_metrics"}),
            },
            "reproducibility": {
                "status": "pass" if lookahead["status"] == "pass" else "fail",
                "ref": f"lookahead.json#{sha256_file(lookahead_path)}",
                **(
                    {}
                    if lookahead["status"] == "pass"
                    else {"reason": "lookahead_replay_not_passing"}
                ),
            },
            "research_credibility": {
                "status": "blocked",
                "reason": "industry_pit_neutralization_pending",
                "ref": "summary.md",
            },
        }
    )
    result = {
        "research_only": True,
        "exploratory_results": True,
        "input_manifest_sha256": panel_hash,
        "metrics_sha256": sha256_file(metrics_path),
        "period_ic_sha256": sha256_file(periods_path),
        "lookahead_sha256": sha256_file(lookahead_path),
        "cache": {
            "enabled": use_cache,
            "result": "miss",
            "research_frame": "hit" if cached_research is not None else "miss",
            "metrics": "hit" if metrics_hit else "miss",
            "lookahead": "hit" if lookahead_hit else "miss",
        },
        "data_coverage": {
            "scope": manifest.get("coverage_scope"),
            "unsupported_markets": manifest.get("unsupported_markets", {}),
        },
        "gate_unlock": False,
        "production_allowed": False,
        **gate,
    }
    write_json(destination / "result.json", result)
    if use_cache:
        _write_result_cache_meta(
            root,
            destination,
            manifest,
            panel_hash,
            result_key,
        )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path("data/cn_equity_panel"),
        help="directory containing manifest_panel.json and panel_daily/",
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--min-cross-section", type=int, default=30)
    parser.add_argument("--lookahead-cutoffs", type=int, default=7)
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument("--refresh-cache", action="store_true")
    parser.add_argument(
        "--clean-cache",
        action="store_true",
        help="move the known research cache directory to cache_trash/<timestamp>",
    )
    parser.add_argument("--clean-only", action="store_true")
    args = parser.parse_args()
    destination = args.output or (args.root / "exploratory_results")
    if args.clean_cache:
        moved = move_cache_to_trash(destination)
        print(
            json.dumps(
                {"cache_trash": str(moved) if moved else None},
                ensure_ascii=False,
            )
        )
    if args.clean_only:
        if not args.clean_cache:
            parser.error("--clean-only requires --clean-cache")
        return
    result = run(
        args.root,
        output=args.output,
        minimum_cross_section=args.min_cross_section,
        lookahead_count=args.lookahead_cutoffs,
        use_cache=not args.no_cache,
        refresh_cache=args.refresh_cache,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
