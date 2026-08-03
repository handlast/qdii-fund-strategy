"""外部数据获取：基金净值、市场指标、汇率、估值等。"""

from __future__ import annotations

import hashlib
import json
import re
import ssl
import shutil
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections.abc import Mapping
from dataclasses import dataclass
import logging
from pathlib import Path
from queue import Empty, Queue
from threading import Thread, local
from typing import Callable, Iterable, TypeVar

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.config import (
    DATA_DIR, LOCAL_LIBS,
    DEFAULT_US_MARKET_DATA_LAG_DAYS, DEFAULT_FX_DATA_LAG_DAYS,
    DEFAULT_LOCAL_DATA_LAG_DAYS, DEFAULT_MACRO_DATA_LAG_DAYS,
    DEFAULT_SHILLER_DATA_LAG_DAYS,
    VIX_HISTORY_URL, VIX_CACHE_FILE, SHILLER_VALUATION_URL, SHILLER_CACHE_FILE,
)
from core.interface_observations import (
    INTERFACE_EXPLICIT_OBSERVED,
    UNKNOWN as INTERFACE_UNKNOWN,
    extract_observation_records,
    parse_observation_date,
    valid_sha256,
)

if LOCAL_LIBS.exists():
    sys.path.insert(0, str(LOCAL_LIBS))

log = logging.getLogger(__name__)

NAV_SOURCE_METADATA_FIELDS = (
    "source_id",
    "source_family",
    "source_version",
    "currency",
    "timezone",
    "date_semantics",
    "sha256",
)
NAV_SOURCE_IDENTITY_FIELDS = NAV_SOURCE_METADATA_FIELDS[:-1]
_UNKNOWN_METADATA_VALUES = frozenset({"", "NA", "N/A", "NONE", "NULL", "UNKNOWN"})

_NAV_SOURCE_DISCOVERY_ROUTE = (
    "official_manager_or_csrc_identity",
    "licensed_vendor_field_dictionary",
)
_NAV_SOURCE_FIELD_LABELS = {
    "date": "NAV date; date semantics require source evidence",
    "nav": "compatibility execution-price column corresponding to unit_nav",
    "unit_nav": "unit NAV",
    "daily_return_pct": "optional daily return percentage",
    "acc_nav": "accumulated NAV; never adjusted_nav",
    "adjusted_nav": "adjusted NAV only when explicitly proven",
}


@dataclass(frozen=True)
class NavFetchOutcome:
    """One fetch attempt with an explicit retry classification."""

    value: object | None = None
    temporary: bool = False
    error: BaseException | None = None

    @property
    def succeeded(self) -> bool:
        return self.error is None and self.value is not None and self.value is not False


def _metadata_value_present(value: object) -> bool:
    if value is None:
        return False
    try:
        if bool(pd.isna(value)):
            return False
    except (TypeError, ValueError):
        pass
    if isinstance(value, str):
        return value.strip().upper() not in _UNKNOWN_METADATA_VALUES
    return True


def _adjusted_nav_semantics_proven(metadata: Mapping[str, object]) -> bool:
    if metadata.get("adjusted_nav_semantics_proven") is True:
        return True
    proof = metadata.get("adjusted_nav_proof")
    return isinstance(proof, Mapping) and (
        proof.get("explicit") is True
        or str(proof.get("status", "")).strip().lower() == "proven"
    )


def _declares_adjusted_nav(metadata: Mapping[str, object]) -> bool:
    for key in ("return_basis", "selected_basis", "nav_basis_used", "nav_basis", "basis"):
        value = str(metadata.get(key) or "").strip().lower()
        if value in {"adjusted_nav", "adjusted_nav_research_candidate"}:
            return True
    return False


def is_temporary_nav_error(exc: BaseException) -> bool:
    """Return whether an error is safe to retry at the batch layer."""
    status = getattr(exc, "status", None)
    response = getattr(exc, "response", None)
    if status is None and response is not None:
        status = getattr(response, "status_code", None)
    try:
        status_code = int(status) if status is not None else None
    except (TypeError, ValueError):
        status_code = None
    if status_code in {408, 429} or (status_code is not None and 500 <= status_code <= 599):
        return True

    text = f"{type(exc).__name__} {exc}".lower()
    temporary_markers = (
        "timeout",
        "timed out",
        "connection",
        "temporarily unavailable",
        "remote end closed",
        "reset by peer",
        "http 408",
        "http 429",
        "http 5",
        "status code 429",
        "status code 5",
    )
    if any(marker in text for marker in temporary_markers):
        return True
    return re.search(r"(?<!\d)(?:408|429|5\d{2})(?!\d)", text) is not None


def _merge_nav_source_metadata(
    df: pd.DataFrame,
    source_metadata: Mapping[str, object] | None,
) -> dict[str, object]:
    attrs = df.attrs if isinstance(df.attrs, dict) else {}
    inherited = attrs.get("source_metadata")
    metadata: dict[str, object] = {field: None for field in NAV_SOURCE_METADATA_FIELDS}
    if isinstance(inherited, Mapping):
        metadata.update(dict(inherited))
    if source_metadata is not None:
        metadata.update(dict(source_metadata))
    for field in NAV_SOURCE_METADATA_FIELDS:
        value = metadata.get(field)
        try:
            if bool(pd.isna(value)):
                metadata[field] = None
        except (TypeError, ValueError):
            pass
    return metadata


def attach_nav_source_metadata(
    df: pd.DataFrame,
    source_metadata: Mapping[str, object] | None = None,
) -> pd.DataFrame:
    """Attach an explicit, non-inferred source contract to a NAV frame.

    Missing fields remain ``None``.  In particular, an ``acc_nav`` column is
    never relabeled as ``adjusted_nav``.  A caller may provide adjusted NAV
    only together with an explicit field-semantics proof.
    """
    if not isinstance(df, pd.DataFrame):
        raise TypeError("NAV source metadata requires a pandas DataFrame")

    metadata = _merge_nav_source_metadata(df, source_metadata)
    adjusted_proven = _adjusted_nav_semantics_proven(metadata)
    adjusted_complete = False
    if "adjusted_nav" in df.columns:
        values = pd.to_numeric(df["adjusted_nav"], errors="coerce")
        adjusted_complete = bool(values.notna().all() and (values > 0).all())

    if _declares_adjusted_nav(metadata) and not adjusted_proven:
        raise ValueError("adjusted_nav requires explicit source field semantics proof")
    if _declares_adjusted_nav(metadata) and not adjusted_complete:
        raise ValueError("adjusted_nav declaration requires a complete positive adjusted_nav column")
    if adjusted_complete and not adjusted_proven:
        raise ValueError("adjusted_nav column requires explicit source field semantics proof")

    df.attrs["source_metadata"] = metadata
    return df


def _nav_metadata_path(path: Path) -> Path:
    return path.with_suffix(".metadata.json")


def _read_nav_sidecar(path: Path) -> dict[str, object]:
    metadata_path = _nav_metadata_path(path)
    if not metadata_path.exists():
        return {}
    try:
        payload = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return dict(payload) if isinstance(payload, Mapping) else {}


def _nav_coverage(frame: pd.DataFrame) -> tuple[str, str]:
    if "date" not in frame.columns or frame.empty:
        return "", ""
    dates = pd.to_datetime(frame["date"], errors="coerce").dropna()
    if dates.empty:
        return "", ""
    return dates.min().strftime("%Y-%m-%d"), dates.max().strftime("%Y-%m-%d")


def _build_nav_sidecar_metadata(
    frame: pd.DataFrame,
    path: Path,
    *,
    source_metadata: Mapping[str, object] | None,
    basis: Mapping[str, object],
) -> dict[str, object]:
    metadata = _read_nav_sidecar(path)
    if source_metadata is not None:
        metadata.update(dict(source_metadata))

    for field in NAV_SOURCE_IDENTITY_FIELDS:
        if not _metadata_value_present(metadata.get(field)):
            metadata[field] = None

    coverage_start, coverage_end = _nav_coverage(frame)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    columns = [str(column) for column in frame.columns]
    acc_present = "acc_nav" in frame.columns
    gate_snapshot = metadata.get("gate_snapshot")
    gate = dict(gate_snapshot) if isinstance(gate_snapshot, Mapping) else {}
    gate.update(
        {
            "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
            "gate_unlock": False,
            "production_allowed": False,
        }
    )
    field_labels = dict(_NAV_SOURCE_FIELD_LABELS)
    observation_records = extract_observation_records(metadata)
    observation_dates = sorted(
        {
            parsed
            for record in observation_records
            if (parsed := parse_observation_date(record.get("date") or record.get("nav_date")))
        }
    )
    response_hashes = sorted(
        {
            str(record.get("response_sha256") or record.get("raw_response_sha256") or "")
            .strip()
            .lower()
            for record in observation_records
            if valid_sha256(record.get("response_sha256") or record.get("raw_response_sha256"))
        }
    )
    # Newly written sidecars advertise the isolated lane explicitly as
    # disabled unless the caller supplies a complete, separately validated
    # observation packet.  Existing sidecars remain readable and are never
    # promoted merely because these compatibility fields are absent.
    interface_status = str(
        metadata.get("interface_observation_status") or INTERFACE_UNKNOWN
    ).strip().upper()
    interface_observed = bool(
        metadata.get("interface_observed_research_only") is True
        and interface_status == INTERFACE_EXPLICIT_OBSERVED
    )

    metadata.update(
        {
            "sha256": digest,
            "sha256_verified": True,
            "row_count": int(len(frame)),
            "columns": columns,
            "coverage_start": coverage_start,
            "coverage_end": coverage_end,
            "nav_basis_used": str(basis["nav_basis_used"]),
            "return_basis": str(basis["return_basis"]),
            "research_only": True,
            "production_allowed": False,
            "adjusted_nav_semantics_proven": False,
            "acc_nav_research_only": acc_present,
            "acc_nav_basis": "acc_nav_research_only" if acc_present else None,
            "source_discovery_route": list(_NAV_SOURCE_DISCOVERY_ROUTE),
            "source_retrieval_route": list(_NAV_SOURCE_DISCOVERY_ROUTE),
            "source_field_labels": field_labels,
            "field_labels": field_labels,
            "source_evidence_status": "not_proven",
            "source_approval_status": "not_approved",
            "gate_snapshot": gate,
            "gate_status": gate["gate_status"],
            "gate_unlock": False,
            "backtest_credibility": "BACKTEST_CREDIBILITY_BLOCKED",
            "eligible_for_production_backtest": False,
            "interface_observation_status": interface_status,
            "interface_observed_research_only": interface_observed,
            "interface_observation_count": len(observation_records),
            "interface_unique_date_count": len(observation_dates),
            "interface_date_start": observation_dates[0] if observation_dates else None,
            "interface_date_end": observation_dates[-1] if observation_dates else None,
            "interface_response_sha256": response_hashes,
        }
    )
    metadata["missing_source_metadata"] = [
        field
        for field in NAV_SOURCE_IDENTITY_FIELDS
        if not _metadata_value_present(metadata.get(field))
    ]
    metadata["source_metadata_complete"] = not metadata["missing_source_metadata"]
    return metadata


def write_nav_metadata_sidecar(
    path: str | Path,
    *,
    source_metadata: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Write metadata for an existing NAV CSV without changing its bytes."""
    nav_path = Path(path)
    if not nav_path.is_file():
        raise FileNotFoundError(nav_path)
    if source_metadata is not None and not isinstance(source_metadata, Mapping):
        raise TypeError("source_metadata must be a mapping or None")

    frame = pd.read_csv(nav_path)
    attach_nav_source_metadata(frame, source_metadata)
    from core.metrics import classify_nav_basis

    basis = classify_nav_basis(frame, context=f"write_nav_metadata_sidecar:{nav_path}")
    metadata = _build_nav_sidecar_metadata(
        frame,
        nav_path,
        source_metadata=source_metadata,
        basis=basis,
    )
    _nav_metadata_path(nav_path).write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return metadata


def load_nav_csv_with_metadata(path: str | Path, **read_csv_kwargs: object) -> pd.DataFrame:
    """Load a NAV CSV and attach its adjacent source sidecar, if present."""
    nav_path = Path(path)
    df = pd.read_csv(nav_path, **read_csv_kwargs)
    metadata_path = _nav_metadata_path(nav_path)
    if not metadata_path.exists():
        return df
    try:
        payload = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return df
    if not isinstance(payload, Mapping):
        return df
    metadata = dict(payload)
    declared_sha256 = metadata.get("sha256")
    if declared_sha256:
        digest = hashlib.sha256(nav_path.read_bytes()).hexdigest()
        metadata["sha256_verified"] = digest == str(declared_sha256).strip().lower()
    df.attrs["source_metadata"] = metadata
    return df


def write_nav_csv_with_metadata(
    df: pd.DataFrame,
    path: str | Path,
    *,
    source_metadata: Mapping[str, object] | None = None,
    encoding: str = "utf-8",
) -> dict[str, object]:
    """Write a NAV CSV and deterministic ``.metadata.json`` sidecar.

    The SHA-256 is always calculated from the bytes actually written.  Any
    caller-supplied SHA-256 is therefore treated as an input claim and is
    replaced by the verified file digest.
    """
    nav_path = Path(path)
    nav_path.parent.mkdir(parents=True, exist_ok=True)
    attach_nav_source_metadata(df, source_metadata)

    df.to_csv(nav_path, index=False, encoding=encoding)
    metadata_source = dict(df.attrs.get("source_metadata") or {})
    if source_metadata is not None:
        metadata_source.update(dict(source_metadata))
    metadata = write_nav_metadata_sidecar(nav_path, source_metadata=metadata_source)
    df.attrs["source_metadata"] = metadata
    return metadata


# ── 重试与超时 ──────────────────────────────────────────────────────────────

_T = TypeVar("_T")


def _call_with_timeout(
    func: Callable[..., _T],
    args: tuple[object, ...],
    kwargs: dict[str, object],
    timeout_sec: float,
    label: str,
) -> _T:
    result_queue: Queue[tuple[bool, object]] = Queue(maxsize=1)
    display_name = label or getattr(func, "__name__", repr(func))

    def runner() -> None:
        try:
            result_queue.put((True, func(*args, **kwargs)))
        except BaseException as exc:
            result_queue.put((False, exc))

    thread = Thread(target=runner, name=f"data-fetch:{display_name}", daemon=True)
    thread.start()
    thread.join(timeout_sec)
    if thread.is_alive():
        raise TimeoutError(f"{display_name} 超时（{timeout_sec}s）")

    try:
        ok, value = result_queue.get_nowait()
    except Empty as exc:
        raise RuntimeError(f"{display_name} 未返回结果") from exc
    if ok:
        return value  # type: ignore[return-value]
    raise value  # type: ignore[misc]


def _with_retry(
    func: Callable[..., _T],
    *args: object,
    retries: int = 2,
    timeout_sec: float = 30.0,
    delay_base: float = 2.0,
    label: str = "",
    **kwargs: object,
) -> _T:
    """带超时和指数退避的重试包装器。

    用后台 daemon thread 实现超时（Windows 兼容，signal.alarm 不可用）。
    最多重试 retries+1 次（首次 + retries 次重试）。
    """
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            return _call_with_timeout(func, args, kwargs, timeout_sec, label)
        except TimeoutError as exc:
            last_exc = exc
            if attempt < retries:
                wait = delay_base ** attempt
                print(f"  {label or func.__name__} 超时，第 {attempt+1} 次重试（等待 {wait:.0f}s）...")
                time.sleep(wait)
        except Exception as exc:
            last_exc = exc
            if attempt < retries:
                wait = delay_base ** attempt
                print(f"  {label or func.__name__} 失败：{exc}，第 {attempt+1} 次重试（等待 {wait:.0f}s）...")
                time.sleep(wait)
    raise last_exc  # type: ignore[misc]


_Item = TypeVar("_Item")


def _next_nav_worker_count(current: int, cap: int) -> int:
    for target in (8, 12, 16):
        if target > current:
            return min(target, cap)
    return min(current, cap)


def run_adaptive_nav_fetch(
    items: Iterable[_Item],
    fetch_one: Callable[[_Item], NavFetchOutcome | object],
    *,
    on_success: Callable[[_Item, object], None] | None = None,
    item_label: Callable[[_Item], str] = str,
    max_workers: int = 8,
    max_workers_cap: int = 16,
    retry_rounds: int = 1,
) -> tuple[list[_Item], list[_Item]]:
    """Run NAV fetches in adaptive batches and retry temporary failures only."""
    if max_workers < 1:
        raise ValueError("max_workers must be greater than 0")
    if max_workers_cap < 2:
        raise ValueError("max_workers_cap must be at least 2")
    if retry_rounds < 0:
        raise ValueError("retry_rounds must be non-negative")

    pending = list(items)
    workers = min(max_workers, max_workers_cap)
    successful: list[_Item] = []
    terminal_failed: list[_Item] = []
    clean_batches = 0
    round_no = 0

    while pending:
        temporary_failed: list[_Item] = []
        cursor = 0
        while cursor < len(pending):
            batch = pending[cursor:cursor + workers]
            cursor += len(batch)
            batch_temporary_failed: list[_Item] = []
            with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="fund-nav") as pool:
                future_to_item = {pool.submit(fetch_one, item): item for item in batch}
                for future in as_completed(future_to_item):
                    item = future_to_item[future]
                    try:
                        raw_outcome = future.result()
                        outcome = (
                            raw_outcome
                            if isinstance(raw_outcome, NavFetchOutcome)
                            else NavFetchOutcome(value=raw_outcome)
                        )
                    except Exception as exc:
                        outcome = NavFetchOutcome(
                            temporary=is_temporary_nav_error(exc),
                            error=exc,
                        )

                    if outcome.succeeded:
                        try:
                            if on_success is not None:
                                on_success(item, outcome.value)
                        except Exception as exc:
                            outcome = NavFetchOutcome(
                                temporary=is_temporary_nav_error(exc),
                                error=exc,
                            )

                    if outcome.succeeded:
                        successful.append(item)
                    elif outcome.temporary:
                        batch_temporary_failed.append(item)
                    else:
                        terminal_failed.append(item)

            if batch_temporary_failed:
                temporary_failed.extend(batch_temporary_failed)
                workers = max(2, workers // 2)
                clean_batches = 0
            else:
                clean_batches += 1
                if clean_batches >= 2:
                    workers = _next_nav_worker_count(workers, max_workers_cap)
                    clean_batches = 0

        if not temporary_failed:
            break
        if round_no >= retry_rounds:
            terminal_failed.extend(temporary_failed)
            break

        time.sleep(2 ** round_no)
        pending = temporary_failed
        round_no += 1

    if terminal_failed:
        labels = ", ".join(item_label(item) for item in terminal_failed)
        log.info("NAV terminal failures: %d (%s)", len(terminal_failed), labels)
    return successful, terminal_failed


# ── 基金净值 ─────────────────────────────────────────────────────────────────

def _parse_open_fund_nav_history(raw: pd.DataFrame, value_col: str, output_col: str) -> pd.DataFrame:
    df = raw.rename(columns={"净值日期": "date", value_col: output_col}).copy()
    if "date" not in df.columns or output_col not in df.columns:
        raise RuntimeError(f"基金净值数据缺少必要字段：date/{output_col}")
    df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.normalize()
    df[output_col] = pd.to_numeric(df[output_col], errors="coerce")
    df = df[["date", output_col]].dropna(subset=["date", output_col])
    df = df[df[output_col] > 0]
    return df.drop_duplicates("date").sort_values("date").reset_index(drop=True)


def fetch_fund_nav_from_akshare(
    fund_code: str,
    *,
    source_metadata: Mapping[str, object] | None = None,
) -> pd.DataFrame:
    try:
        import akshare as ak
    except Exception as exc:
        raise RuntimeError("无法导入 akshare，请确认 _libs/akshare 或环境安装可用") from exc

    raw = _with_retry(ak.fund_open_fund_info_em, symbol=fund_code, indicator="单位净值走势", period="成立来", retries=2, timeout_sec=45, label=f"基金净值{fund_code}")
    if raw is None or raw.empty:
        raise RuntimeError(f"未获取到基金 {fund_code} 的单位净值走势")

    df = _parse_open_fund_nav_history(raw, "单位净值", "unit_nav")
    if "日增长率" in raw.columns:
        daily_return = raw.rename(columns={"净值日期": "date", "日增长率": "daily_return_pct"}).copy()
        daily_return["date"] = pd.to_datetime(daily_return["date"], errors="coerce").dt.normalize()
        daily_return["daily_return_pct"] = pd.to_numeric(
            daily_return["daily_return_pct"].astype(str).str.replace("%", "", regex=False),
            errors="coerce",
        )
        daily_return = daily_return[["date", "daily_return_pct"]].dropna(subset=["date"]).drop_duplicates("date")
        df = df.merge(daily_return, on="date", how="left")
    df["nav"] = df["unit_nav"]
    unit_cols = ["date", "nav", "unit_nav"]
    if "daily_return_pct" in df.columns:
        unit_cols.append("daily_return_pct")
    df = df[unit_cols].dropna(subset=["date", "unit_nav"]).drop_duplicates("date").sort_values("date")
    if df.empty:
        raise RuntimeError(f"基金 {fund_code} 的净值数据为空或无法解析")

    acc_nav_available = False
    try:
        raw_acc = _with_retry(
            ak.fund_open_fund_info_em,
            symbol=fund_code,
            indicator="累计净值走势",
            period="成立来",
            retries=0,
            timeout_sec=45,
            label=f"基金累计净值{fund_code}",
        )
        if raw_acc is None or raw_acc.empty:
            raise RuntimeError("累计净值走势为空")
        acc_df = _parse_open_fund_nav_history(raw_acc, "累计净值", "acc_nav")
        merged = df.merge(acc_df[["date", "acc_nav"]], on="date", how="left")
        acc_values = pd.to_numeric(merged["acc_nav"], errors="coerce")
        if acc_values.notna().all() and (acc_values > 0).all():
            df = merged
            acc_nav_available = True
        else:
            log.info("基金 %s 累计净值覆盖不足，返回单位净值口径", fund_code)
    except Exception as exc:
        log.info("基金 %s 累计净值获取失败，返回单位净值口径: %s", fund_code, exc)

    result = df.reset_index(drop=True)
    result.attrs.update({
        "nav_type": "unit_nav",
        "execution_nav_basis": "unit_nav",
        "execution_nav_selection": {
            "selected_column": "unit_nav",
            "return_basis": "execution_price_unit_nav",
            "purpose": "execution_price",
        },
        "return_basis": "acc_nav" if acc_nav_available else "unit_nav_unadjusted",
        "source_indicator": "单位净值走势",
        "unit_nav_source_indicator": "单位净值走势",
        "acc_nav_source_indicator": "累计净值走势" if acc_nav_available else "",
        "acc_nav_available": acc_nav_available,
    })
    return attach_nav_source_metadata(result, source_metadata)


# ── 基金申购状态 ─────────────────────────────────────────────────────────────

def fetch_fund_purchase_status(fund_code: str) -> dict[str, object]:
    try:
        import akshare as ak
    except Exception as exc:
        raise RuntimeError("无法导入 akshare，请确认 _libs/akshare 或环境安装可用") from exc

    raw = _with_retry(ak.fund_purchase_em, retries=1, timeout_sec=30, label="申购状态")
    if raw is None or raw.empty:
        raise RuntimeError("未获取到基金申购状态")
    fund_code_str = str(fund_code).zfill(6)
    matched = raw[raw["基金代码"].astype(str).str.zfill(6).eq(fund_code_str)]
    if matched.empty:
        raise RuntimeError(f"基金申购状态中未找到 {fund_code}")
    row = matched.iloc[0]
    limit_amount = pd.to_numeric(pd.Series([row.get("日累计限定金额")]), errors="coerce").iloc[0]
    min_purchase = pd.to_numeric(pd.Series([row.get("购买起点")]), errors="coerce").iloc[0]
    fee_rate = pd.to_numeric(pd.Series([row.get("手续费")]), errors="coerce").iloc[0]
    nav_date_text = str(row.get("最新净值/万份收益-报告时间", "")).strip()
    return {
        "fund_name": row.get("基金简称", ""),
        "fund_type": row.get("基金类型", ""),
        "purchase_status": row.get("申购状态", ""),
        "redeem_status": row.get("赎回状态", ""),
        "next_open_date": row.get("下一开放日", pd.NaT),
        "min_purchase_amount": float(min_purchase) if pd.notna(min_purchase) else np.nan,
        "daily_purchase_limit": float(limit_amount) if pd.notna(limit_amount) else np.nan,
        "daily_purchase_limit_interface": float(limit_amount) if pd.notna(limit_amount) else np.nan,
        "purchase_limit_source": "akshare",
        "purchase_fee_pct": float(fee_rate) if pd.notna(fee_rate) else np.nan,
        "purchase_nav_report_date": nav_date_text,
    }


def fetch_fund_purchase_status_from_csv(path: str | Path | None, fund_code: str) -> dict[str, object] | None:
    if path is None:
        return None
    csv_path = Path(path)
    if not csv_path.exists():
        return None
    raw = pd.read_csv(csv_path)
    if raw is None or raw.empty:
        return None
    col_map = {
        "基金代码": "fund_code", "code": "fund_code", "fund": "fund_code",
        "基金简称": "fund_name", "fund_name": "fund_name",
        "申购状态": "purchase_status", "purchase_status": "purchase_status",
        "赎回状态": "redeem_status", "redeem_status": "redeem_status",
        "购买起点": "min_purchase_amount", "min_purchase_amount": "min_purchase_amount",
        "日累计限定金额": "daily_purchase_limit", "daily_purchase_limit": "daily_purchase_limit",
        "手续费": "purchase_fee_pct", "purchase_fee_pct": "purchase_fee_pct",
        "净值日期": "purchase_nav_report_date", "申购状态净值日期": "purchase_nav_report_date",
        "purchase_nav_report_date": "purchase_nav_report_date",
    }
    df = raw.rename(columns={col: col_map.get(col, col) for col in raw.columns}).copy()
    if "fund_code" in df.columns:
        fund_code_str = str(fund_code).zfill(6)
        df = df[df["fund_code"].astype(str).str.zfill(6).eq(fund_code_str)]
    if df.empty:
        return None
    row = df.iloc[-1]
    limit_amount = pd.to_numeric(pd.Series([row.get("daily_purchase_limit")]), errors="coerce").iloc[0]
    min_purchase = pd.to_numeric(pd.Series([row.get("min_purchase_amount")]), errors="coerce").iloc[0]
    fee_rate = pd.to_numeric(pd.Series([str(row.get("purchase_fee_pct", "")).replace("%", "")]), errors="coerce").iloc[0]
    return {
        "fund_name": row.get("fund_name", ""),
        "fund_type": row.get("fund_type", ""),
        "purchase_status": row.get("purchase_status", ""),
        "redeem_status": row.get("redeem_status", ""),
        "next_open_date": row.get("next_open_date", pd.NaT),
        "min_purchase_amount": float(min_purchase) if pd.notna(min_purchase) else np.nan,
        "daily_purchase_limit": float(limit_amount) if pd.notna(limit_amount) else np.nan,
        "daily_purchase_limit_interface": float(limit_amount) if pd.notna(limit_amount) else np.nan,
        "purchase_limit_source": "csv",
        "purchase_fee_pct": float(fee_rate) if pd.notna(fee_rate) else np.nan,
        "purchase_nav_report_date": str(row.get("purchase_nav_report_date", "")).strip(),
        "source": str(csv_path),
    }


# ── 美股/指数 ────────────────────────────────────────────────────────────────

def fetch_us_index_from_akshare(symbol: str = ".INX") -> pd.DataFrame:
    try:
        import akshare as ak
    except Exception as exc:
        raise RuntimeError("无法导入 akshare，请确认 _libs/akshare 或环境安装可用") from exc

    raw = _with_retry(ak.index_us_stock_sina, symbol=symbol, retries=2, timeout_sec=45, label=f"美股指数{symbol}")
    if raw is None or raw.empty:
        raise RuntimeError(f"未获取到美股指数 {symbol} 数据")

    rename_map = {
        "date": "date", "open": "sp500_open", "high": "sp500_high_price",
        "low": "sp500_low_price", "close": "sp500_close",
        "volume": "sp500_volume", "amount": "sp500_amount",
    }
    df = raw.rename(columns={k: v for k, v in rename_map.items() if k in raw.columns}).copy()
    df["date"] = pd.to_datetime(df["date"])
    keep_cols = [col for col in rename_map.values() if col in df.columns]
    for col in keep_cols:
        if col != "date":
            df[col] = pd.to_numeric(df[col], errors="coerce")
    if "sp500_close" not in df.columns:
        raise RuntimeError(f"美股指数 {symbol} 数据缺少 close 字段")
    df = df[keep_cols].dropna(subset=["date", "sp500_close"]).drop_duplicates("date").sort_values("date")
    if df.empty:
        raise RuntimeError(f"美股指数 {symbol} 数据为空或无法解析")
    return df.reset_index(drop=True)


def fetch_vix_from_cboe() -> pd.DataFrame:
    DATA_DIR.mkdir(exist_ok=True)
    errors = []
    raw = None
    for _ in range(3):
        try:
            raw = pd.read_csv(VIX_HISTORY_URL)
            raw.to_csv(VIX_CACHE_FILE, index=False)
            break
        except Exception as exc:
            errors.append(str(exc))
    if raw is None:
        if VIX_CACHE_FILE.exists():
            print(f"VIX 在线获取失败，使用本地缓存：{VIX_CACHE_FILE}")
            raw = pd.read_csv(VIX_CACHE_FILE)
        else:
            raise RuntimeError("; ".join(errors))
    df = raw.rename(columns={"DATE": "date", "CLOSE": "vix_close"}).copy()
    df["date"] = pd.to_datetime(df["date"])
    df["vix_close"] = pd.to_numeric(df["vix_close"], errors="coerce")
    df = df[["date", "vix_close"]].dropna().drop_duplicates("date").sort_values("date")
    if df.empty:
        raise RuntimeError("VIX 数据为空或无法解析")
    return df.reset_index(drop=True)


def fetch_fred_series(series_id: str, value_col: str) -> pd.DataFrame:
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    raw = _with_retry(pd.read_csv, url, retries=2, timeout_sec=30, label=f"FRED:{series_id}")
    df = raw.rename(columns={"observation_date": "date", series_id: value_col}).copy()
    df["date"] = pd.to_datetime(df["date"])
    df[value_col] = pd.to_numeric(df[value_col], errors="coerce")
    df = df[["date", value_col]].dropna().drop_duplicates("date").sort_values("date")
    if df.empty:
        raise RuntimeError(f"FRED {series_id} 数据为空或无法解析")
    return df.reset_index(drop=True)


def fetch_us10y_from_akshare() -> pd.DataFrame:
    try:
        import akshare as ak
    except Exception as exc:
        raise RuntimeError("无法导入 akshare，请确认 _libs/akshare 或环境安装可用") from exc

    raw = _with_retry(ak.bond_zh_us_rate, start_date="19901219", retries=1, timeout_sec=30, label="中美国债")
    if raw is None or raw.empty:
        raise RuntimeError("未获取到中美国债收益率数据")
    df = raw.rename(columns={"日期": "date", "美国国债收益率10年": "us10y_yield"}).copy()
    df["date"] = pd.to_datetime(df["date"])
    df["us10y_yield"] = pd.to_numeric(df["us10y_yield"], errors="coerce")
    df = df[["date", "us10y_yield"]].dropna().drop_duplicates("date").sort_values("date")
    if df.empty:
        raise RuntimeError("美国10年期国债收益率数据为空或无法解析")
    return df.reset_index(drop=True)


# ── 汇率 ─────────────────────────────────────────────────────────────────────

def fetch_usdcny_from_akshare() -> pd.DataFrame:
    try:
        import akshare as ak
    except Exception as exc:
        raise RuntimeError("无法导入 akshare，请确认 _libs/akshare 或环境安装可用") from exc

    errors = []
    for symbol in ("USDCNYC", "USDCNH"):
        try:
            raw = _with_retry(ak.forex_hist_em, symbol=symbol, retries=1, timeout_sec=30, label=f"USDCNY:{symbol}")
            if raw is None or raw.empty:
                raise RuntimeError(f"{symbol} 数据为空")
            df = raw.rename(columns={"日期": "date", "最新价": "usdcny"}).copy()
            df["date"] = pd.to_datetime(df["date"])
            df["usdcny"] = pd.to_numeric(df["usdcny"], errors="coerce")
            df = df[["date", "usdcny"]].dropna().drop_duplicates("date").sort_values("date")
            if df.empty:
                raise RuntimeError(f"{symbol} 数据为空或无法解析")
            return df.reset_index(drop=True)
        except Exception as exc:
            errors.append(f"{symbol}: {exc}")
    raise RuntimeError("; ".join(errors))


def fetch_usdcny_from_boc(start_date: str = "19901219", end_date: str | None = None) -> pd.DataFrame:
    try:
        import akshare as ak
    except Exception as exc:
        raise RuntimeError("无法导入 akshare，请确认 _libs/akshare 或环境安装可用") from exc

    if end_date is None:
        end_date = pd.Timestamp.today().strftime("%Y%m%d")
    raw = _with_retry(ak.currency_boc_sina, symbol="美元", start_date=start_date, end_date=end_date, retries=1, timeout_sec=30, label="中行汇率")
    if raw is None or raw.empty:
        raise RuntimeError("未获取到中行美元人民币牌价数据")
    df = raw.rename(columns={"日期": "date", "中行钞卖价/汇卖价": "usdcny"}).copy()
    df["date"] = pd.to_datetime(df["date"])
    df["usdcny"] = pd.to_numeric(df["usdcny"], errors="coerce") / 100.0
    df = df[["date", "usdcny"]].dropna().drop_duplicates("date").sort_values("date")
    if df.empty:
        raise RuntimeError("中行美元人民币牌价数据为空或无法解析")
    return df.reset_index(drop=True)


# ── ETF/商品 ─────────────────────────────────────────────────────────────────

def apply_availability_lag(df: pd.DataFrame, lag_days: int = 0) -> pd.DataFrame:
    if df is None or df.empty or lag_days <= 0:
        return df
    out = df.copy()
    out["date"] = pd.to_datetime(out["date"]) + pd.Timedelta(days=int(lag_days))
    return out.drop_duplicates("date", keep="last").sort_values("date").reset_index(drop=True)


def fetch_us_etf_from_akshare(symbol: str, prefix: str) -> pd.DataFrame:
    try:
        import akshare as ak
    except Exception as exc:
        raise RuntimeError("无法导入 akshare，请确认 _libs/akshare 或环境安装可用") from exc

    raw = _with_retry(ak.stock_us_daily, symbol=symbol, adjust="", retries=1, timeout_sec=30, label=f"ETF:{symbol}")
    if raw is None or raw.empty:
        raise RuntimeError(f"未获取到 {symbol} 日线数据")
    df = raw.rename(columns={
        "date": "date", "open": f"{prefix}_open", "high": f"{prefix}_high",
        "low": f"{prefix}_low", "close": f"{prefix}_close", "volume": f"{prefix}_volume",
    }).copy()
    df["date"] = pd.to_datetime(df["date"])
    keep_cols = ["date", f"{prefix}_open", f"{prefix}_high", f"{prefix}_low", f"{prefix}_close", f"{prefix}_volume"]
    for col in keep_cols:
        if col != "date":
            df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df[keep_cols].dropna(subset=["date", f"{prefix}_close"]).drop_duplicates("date").sort_values("date")
    if df.empty:
        raise RuntimeError(f"{symbol} 日线数据为空或无法解析")
    return df.reset_index(drop=True)


def fetch_yfinance_ohlcv(symbol: str, prefix: str, start: str = "1990-01-01") -> pd.DataFrame:
    try:
        import yfinance as yf
    except Exception as exc:
        raise RuntimeError("无法导入 yfinance") from exc

    raw = _with_retry(yf.download, symbol, start=start, progress=False, auto_adjust=False, threads=False, retries=1, timeout_sec=45, label=f"yfinance:{symbol}")
    if raw is None or raw.empty:
        raise RuntimeError(f"yfinance 未获取到 {symbol} 数据")
    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = [col[0] if isinstance(col, tuple) else col for col in raw.columns]
    df = raw.reset_index().rename(columns={
        "Date": "date", "Open": f"{prefix}_open", "High": f"{prefix}_high",
        "Low": f"{prefix}_low", "Close": f"{prefix}_close", "Volume": f"{prefix}_volume",
    })
    keep_cols = ["date", f"{prefix}_open", f"{prefix}_high", f"{prefix}_low", f"{prefix}_close", f"{prefix}_volume"]
    df["date"] = pd.to_datetime(df["date"]).dt.tz_localize(None)
    for col in keep_cols:
        if col != "date" and col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df[keep_cols].dropna(subset=["date", f"{prefix}_close"]).drop_duplicates("date").sort_values("date")
    if df.empty:
        raise RuntimeError(f"yfinance {symbol} 数据为空或无法解析")
    return df.reset_index(drop=True)


def fetch_global_index_from_akshare(symbol: str, prefix: str) -> pd.DataFrame:
    try:
        import akshare as ak
    except Exception as exc:
        raise RuntimeError("无法导入 akshare，请确认 _libs/akshare 或环境安装可用") from exc

    raw = _with_retry(ak.index_global_hist_em, symbol=symbol, retries=1, timeout_sec=30, label=f"全球指数{symbol}")
    if raw is None or raw.empty:
        raise RuntimeError(f"未获取到全球指数 {symbol} 数据")
    df = raw.rename(columns={
        "日期": "date", "今开": f"{prefix}_open", "最新价": f"{prefix}_close",
        "最高": f"{prefix}_high", "最低": f"{prefix}_low",
    }).copy()
    df["date"] = pd.to_datetime(df["date"])
    keep_cols = ["date", f"{prefix}_open", f"{prefix}_high", f"{prefix}_low", f"{prefix}_close"]
    for col in keep_cols:
        if col != "date" and col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df[keep_cols].dropna(subset=["date", f"{prefix}_close"]).drop_duplicates("date").sort_values("date")
    df[f"{prefix}_source"] = f"akshare:{symbol}"
    if df.empty:
        raise RuntimeError(f"全球指数 {symbol} 数据为空或无法解析")
    return df.reset_index(drop=True)


def fetch_stooq_etf(symbol: str, prefix: str) -> pd.DataFrame:
    url = f"https://stooq.com/q/d/l/?s={symbol.lower()}&i=d"
    raw = _with_retry(pd.read_csv, url, retries=1, timeout_sec=30, label=f"Stooq:{symbol}")
    if raw is None or raw.empty:
        raise RuntimeError(f"Stooq {symbol} 数据为空")
    df = raw.rename(columns={
        "Date": "date", "Open": f"{prefix}_open", "High": f"{prefix}_high",
        "Low": f"{prefix}_low", "Close": f"{prefix}_close", "Volume": f"{prefix}_volume",
    }).copy()
    df["date"] = pd.to_datetime(df["date"])
    keep_cols = ["date", f"{prefix}_open", f"{prefix}_high", f"{prefix}_low", f"{prefix}_close", f"{prefix}_volume"]
    for col in keep_cols:
        if col != "date" and col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df[keep_cols].dropna(subset=["date", f"{prefix}_close"]).drop_duplicates("date").sort_values("date")
    if df.empty:
        raise RuntimeError(f"Stooq {symbol} 数据为空或无法解析")
    return df.reset_index(drop=True)


# ── 基金基本面 ──────────────────────────────────────────────────────────────

def fetch_fund_sector_concentration(fund_code: str) -> dict[str, object]:
    """获取基金行业集中度：第一大行业占比、前三大行业占比、行业数。

    返回 dict: top1_pct, top3_pct, sector_count, top_sector, quarter
    """
    import akshare as ak

    from core.config import CACHE_DIR, CACHE_TTL_HOURS
    import json, time

    cache_file = CACHE_DIR / f"sector_conc_{fund_code}.json"
    if cache_file.exists():
        age_h = (time.time() - cache_file.stat().st_mtime) / 3600
        if age_h < CACHE_TTL_HOURS:
            return json.loads(cache_file.read_text(encoding="utf-8"))

    now = pd.Timestamp.now()
    year = now.year
    df = _with_retry(ak.fund_portfolio_industry_allocation_em, symbol=str(fund_code).zfill(6), date=str(year), retries=1, timeout_sec=30, label=f"行业集中度{fund_code}")
    if df.empty and year > 2020:
        df = _with_retry(ak.fund_portfolio_industry_allocation_em, symbol=str(fund_code).zfill(6), date=str(year - 1), retries=1, timeout_sec=30, label=f"行业集中度{fund_code}(上年)")
    if df.empty:
        return {"top1_pct": 50.0, "top3_pct": 80.0, "sector_count": 5, "top_sector": "未知", "quarter": ""}

    quarters = df["截止时间"].unique()
    latest_q = sorted(quarters)[-1]
    latest = df[df["截止时间"] == latest_q].copy()
    latest = latest.sort_values("占净值比例", ascending=False).reset_index(drop=True)

    top1 = float(latest.iloc[0]["占净值比例"]) if len(latest) > 0 else 50.0
    top3 = float(latest.head(3)["占净值比例"].sum()) if len(latest) >= 3 else top1
    top_sector = str(latest.iloc[0]["行业类别"]) if len(latest) > 0 else "未知"

    result = {
        "top1_pct": top1,
        "top3_pct": top3,
        "sector_count": len(latest),
        "top_sector": top_sector,
        "quarter": str(latest_q),
    }

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return result


def fetch_fund_basic_info(fund_code: str) -> dict[str, object]:
    """获取基金基本面：费率、规模、成立日期、类型。

    返回 dict: mgmt_fee, custody_fee, sales_fee, aum, inception_date, fund_type
    """
    import akshare as ak

    result = {"mgmt_fee": 1.2, "custody_fee": 0.2, "sales_fee": 0.0, "aum": 0.0, "inception_date": "", "fund_type": ""}

    try:
        info = _with_retry(ak.fund_individual_basic_info_xq, symbol=str(fund_code).zfill(6), retries=1, timeout_sec=30, label=f"基金信息{fund_code}")
        for _, row in info.iterrows():
            item, val = str(row.get("item", "")), str(row.get("value", ""))
            if item == "最新规模":
                try:
                    result["aum"] = float(val.replace("亿", "").replace(",", ""))
                except ValueError:
                    pass
            elif item == "成立时间":
                result["inception_date"] = val
            elif item == "基金类型":
                result["fund_type"] = val
    except Exception:
        pass

    try:
        detail = _with_retry(ak.fund_individual_detail_info_xq, symbol=str(fund_code).zfill(6), retries=1, timeout_sec=30, label=f"基金费率{fund_code}")
        for _, row in detail.iterrows():
            fee_type, fee_val = str(row.get("费用类型", "")), str(row.get("条件或名称", "")), float(row.get("费用", 0))
            if "管理费" in fee_val:
                result["mgmt_fee"] = float(row.get("费用", 1.2))
            elif "托管费" in fee_val:
                result["custody_fee"] = float(row.get("费用", 0.2))
            elif "销售服务费" in fee_val:
                result["sales_fee"] = float(row.get("费用", 0.0))
    except Exception:
        pass

    return result


# ── QDII 纯度 ────────────────────────────────────────────────────────────────

def fetch_qdii_purity(fund_code: str) -> float:
    """获取 QDII 基金海外持仓占比（0~1）。

    通过天天基金持仓数据判断每只股票是海外还是 A 股：
    - 纯字母代码 → 美股
    - 5 位数字以 0 开头 → 港股
    - 带国家后缀（JP/LN/DE 等）→ 其他海外市场
    - 6 位纯数字 → A 股
    返回海外持仓市值占总持仓市值的比例。
    """
    import akshare as ak

    from core.config import CACHE_DIR, CACHE_TTL_HOURS
    import json, time

    cache_file = CACHE_DIR / f"qdii_purity_{fund_code}.json"
    if cache_file.exists():
        age_h = (time.time() - cache_file.stat().st_mtime) / 3600
        if age_h < CACHE_TTL_HOURS:
            return json.loads(cache_file.read_text())["purity"]

    OVERSEAS_SUFFIXES = {"JP", "LN", "DE", "FP", "GY", "TI", "NA", "SM", "DC", "SS", "KS", "TT", "SI", "HK", "AU", "PL", "NO", "SE", "NL"}

    def _is_overseas(code: str) -> bool:
        code = str(code).strip()
        if not code:
            return False
        if code.isdigit():
            if len(code) == 6:
                return False
            return True
        for suffix in OVERSEAS_SUFFIXES:
            if code.endswith(suffix) and len(code) > len(suffix):
                return True
        return code.isalpha()

    now = pd.Timestamp.now()
    year = now.year
    df = _with_retry(ak.fund_portfolio_hold_em, symbol=str(fund_code).zfill(6), date=str(year), retries=1, timeout_sec=30, label=f"QDII持仓{fund_code}")
    if df.empty and year > 2020:
        df = _with_retry(ak.fund_portfolio_hold_em, symbol=str(fund_code).zfill(6), date=str(year - 1), retries=1, timeout_sec=30, label=f"QDII持仓{fund_code}(上年)")
    if df.empty:
        raise RuntimeError(f"基金 {fund_code} 无持仓数据")

    quarters = df["季度"].unique()
    latest_q = sorted(quarters)[-1]
    latest = df[df["季度"] == latest_q].copy()

    latest["is_overseas"] = latest["股票代码"].apply(_is_overseas)
    total_value = latest["持仓市值"].sum()
    overseas_value = latest.loc[latest["is_overseas"], "持仓市值"].sum()
    purity = overseas_value / total_value if total_value > 0 else 0.5

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps({
        "fund_code": fund_code, "purity": purity,
        "overseas_value": overseas_value, "total_value": total_value,
        "quarter": latest_q, "stock_count": len(latest),
    }, ensure_ascii=False), encoding="utf-8")

    print(f"  QDII 纯度 {fund_code}：{purity:.1%} 海外（{latest_q}，{len(latest)} 只股票）")
    return purity


# ── QDII 溢价 ────────────────────────────────────────────────────────────────

def fetch_qdii_premium_from_jsl(fund_code: str) -> pd.DataFrame:
    try:
        import akshare as ak
    except Exception as exc:
        raise RuntimeError("无法导入 akshare，请确认 _libs/akshare 或环境安装可用") from exc

    fund_code_str = str(fund_code).zfill(6)
    rows = []
    for func_name in ("qdii_e_index_jsl", "qdii_e_comm_jsl", "qdii_a_index_jsl"):
        func = getattr(ak, func_name, None)
        if func is None:
            continue
        try:
            raw = _with_retry(func, retries=1, timeout_sec=20, label=f"QDII溢价:{func_name}")
        except Exception:
            continue
        if raw is None or raw.empty or "代码" not in raw.columns:
            continue
        matched = raw[raw["代码"].astype(str).str.zfill(6).eq(fund_code_str)]
        if not matched.empty:
            rows.append(matched.iloc[0])

    if not rows:
        raise RuntimeError(f"集思录 QDII 列表中未找到 {fund_code}")
    row = rows[0]
    date_col = "估值日期" if "估值日期" in row.index and pd.notna(row.get("估值日期")) else "净值日期"
    premium_col = "T-1溢价率" if "T-1溢价率" in row.index else "溢价率"
    premium_text = str(row.get(premium_col, "")).replace("%", "").strip()
    df = pd.DataFrame({
        "date": [pd.to_datetime(row.get(date_col), errors="coerce")],
        "qdii_premium_pct": [pd.to_numeric(pd.Series([premium_text]), errors="coerce").iloc[0]],
    })
    df = df.dropna(subset=["date"]).drop_duplicates("date").sort_values("date")
    if df.empty:
        raise RuntimeError(f"集思录 QDII {fund_code} 溢价数据为空或无法解析")
    return df.reset_index(drop=True)


# ── CSV 工具 ──────────────────────────────────────────────────────────────────

def read_optional_csv(
    path: str | Path | None,
    required_any: Iterable[str],
    label: str,
    column_map: dict[str, str] | None = None,
) -> pd.DataFrame | None:
    if path is None:
        return None
    csv_path = Path(path)
    if not csv_path.exists():
        print(f"{label} CSV 不存在，相关指标将使用其他来源或中性分：{csv_path}")
        return None

    raw = pd.read_csv(csv_path)
    if raw is None or raw.empty:
        return None
    if column_map:
        raw = raw.rename(columns={col: column_map.get(col, col) for col in raw.columns})

    date_candidates = ("date", "Date", "日期", "交易日期", "observation_date")
    date_col = next((col for col in date_candidates if col in raw.columns), None)
    if date_col is None:
        raise ValueError(f"{label} CSV 缺少日期列，支持列名：{', '.join(date_candidates)}")

    df = raw.rename(columns={date_col: "date"}).copy()
    if df.empty:
        return None
    df["date"] = pd.to_datetime(df["date"])
    available = [col for col in required_any if col in df.columns]
    if not available:
        raise ValueError(f"{label} CSV 至少需要一个数据列：{', '.join(required_any)}")
    for col in available:
        if col != "dxy_source":
            df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df[["date", *available]].dropna(subset=["date"]).drop_duplicates("date").sort_values("date")
    return df.reset_index(drop=True)


def normalize_market_csv(path: str | Path | None) -> pd.DataFrame | None:
    if path is None:
        return None
    col_map = {
        "sp500": "sp500_close", "spx": "sp500_close", "SPX": "sp500_close",
        "标普500": "sp500_close", "标普500收盘": "sp500_close",
        "sp500_open": "sp500_open", "sp500_high": "sp500_high_price",
        "sp500_low": "sp500_low_price", "sp500_volume": "sp500_volume",
        "vix": "vix_close", "VIX": "vix_close", "vix_close": "vix_close",
        "us10y": "us10y_yield", "DGS10": "us10y_yield", "美国10年国债": "us10y_yield", "us10y_yield": "us10y_yield",
        "tips10y": "us10y_real_yield", "DFII10": "us10y_real_yield", "实际利率": "us10y_real_yield", "us10y_real_yield": "us10y_real_yield",
        "hy_credit_spread": "hy_credit_spread", "BAMLH0A0HYM2": "hy_credit_spread", "信用利差": "hy_credit_spread", "高收益信用利差": "hy_credit_spread",
        "usdcny": "usdcny", "USDCNY": "usdcny", "美元人民币": "usdcny",
        "dxy": "dxy_close", "DXY": "dxy_close", "美元指数": "dxy_close", "dxy_close": "dxy_close",
        "spy": "spy_close", "SPY": "spy_close", "spy_close": "spy_close",
        "rsp": "rsp_close", "RSP": "rsp_close", "rsp_close": "rsp_close",
        "qqq": "qqq_close", "QQQ": "qqq_close", "qqq_close": "qqq_close",
        "qdii_premium": "qdii_premium_pct", "qdii_premium_pct": "qdii_premium_pct", "QDII溢价": "qdii_premium_pct", "溢价率": "qdii_premium_pct",
        "above_50dma_pct": "sp500_above_50dma_pct", "above_200dma_pct": "sp500_above_200dma_pct",
        "advance_decline_line": "sp500_advance_decline_line", "new_highs_new_lows": "sp500_new_highs_new_lows",
    }
    wanted = (
        "sp500_open", "sp500_high_price", "sp500_low_price", "sp500_close", "sp500_volume",
        "vix_close", "us10y_yield", "us10y_real_yield", "hy_credit_spread", "usdcny", "dxy_close",
        "dxy_source", "spy_close", "spy_volume", "rsp_close", "rsp_volume", "qqq_close", "qqq_volume",
        "qdii_premium_pct", "sp500_pe", "sp500_forward_pe", "sp500_cape",
        "sp500_above_50dma_pct", "sp500_above_200dma_pct", "sp500_advance_decline_line", "sp500_new_highs_new_lows",
    )
    df = read_optional_csv(path, wanted, "本地市场数据", col_map)
    if df is None:
        return None
    if "dxy_close" in df.columns and "dxy_source" not in df.columns:
        df["dxy_source"] = f"csv:{Path(path).name}"
    return df


def normalize_sp500_valuation_csv(path: str | Path | None) -> pd.DataFrame | None:
    col_map = {
        "pe": "sp500_pe", "PE": "sp500_pe", "ttm_pe": "sp500_pe", "pe_ttm": "sp500_pe",
        "市盈率": "sp500_pe", "市盈率TTM": "sp500_pe", "市盈率(TTM)": "sp500_pe",
        "forward_pe": "sp500_forward_pe", "Forward PE": "sp500_forward_pe", "forwardPE": "sp500_forward_pe",
        "预期市盈率": "sp500_forward_pe", "远期市盈率": "sp500_forward_pe",
        "cape": "sp500_cape", "CAPE": "sp500_cape", "shiller_pe": "sp500_cape", "Shiller PE": "sp500_cape", "席勒市盈率": "sp500_cape",
    }
    return read_optional_csv(path, ("sp500_pe", "sp500_forward_pe", "sp500_cape"), "标普500估值", col_map)


def download_file_with_fallback(url: str, cache_path: Path, timeout: int = 45) -> Path:
    DATA_DIR.mkdir(exist_ok=True)
    tmp_path = cache_path.with_suffix(cache_path.suffix + ".download")
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    errors = []
    for context in (ssl.create_default_context(), ssl._create_unverified_context()):
        try:
            with urllib.request.urlopen(request, context=context, timeout=timeout) as response:
                tmp_path.write_bytes(response.read())
            shutil.move(str(tmp_path), str(cache_path))
            return cache_path
        except Exception as exc:
            errors.append(str(exc))
            try:
                tmp_path.unlink()
            except OSError:
                pass
    if cache_path.exists():
        print(f"Shiller 估值在线下载失败，使用本地缓存：{cache_path}")
        return cache_path
    raise RuntimeError("; ".join(errors))


def parse_shiller_excel(path: str | Path) -> pd.DataFrame:
    raw = pd.read_excel(path, sheet_name=0, header=None)
    header_rows = raw.index[raw.iloc[:, 0].astype(str).str.strip().eq("Date")]
    if len(header_rows) == 0:
        raise RuntimeError("Shiller Excel 未找到 Date 表头行")
    header_row = int(header_rows[0])
    data = raw.iloc[header_row + 1 :, [0, 1, 3, 10]].copy()
    data.columns = ["date_decimal", "sp500_price", "sp500_earnings", "sp500_cape"]
    for col in data.columns:
        data[col] = pd.to_numeric(data[col], errors="coerce")
    data = data.dropna(subset=["date_decimal", "sp500_price"]).copy()
    year = np.floor(data["date_decimal"]).astype(int)
    month = ((data["date_decimal"] - year) * 100).round().astype(int).clip(1, 12)
    data["date"] = pd.to_datetime({"year": year, "month": month, "day": 1}, errors="coerce") + pd.offsets.MonthEnd(0)
    data["sp500_pe"] = data["sp500_price"] / data["sp500_earnings"].replace(0, np.nan)
    out = data[["date", "sp500_pe", "sp500_cape"]].dropna(subset=["date"]).drop_duplicates("date").sort_values("date")
    if out.empty:
        raise RuntimeError("Shiller 估值数据为空或无法解析")
    return out.reset_index(drop=True)


def fetch_shiller_valuation() -> pd.DataFrame:
    excel_path = download_file_with_fallback(SHILLER_VALUATION_URL, SHILLER_CACHE_FILE)
    df = parse_shiller_excel(excel_path)
    csv_cache = DATA_DIR / "sp500_valuation_auto.csv"
    df.to_csv(csv_cache, index=False, encoding="utf-8-sig")
    return df


def normalize_sp500_breadth_csv(path: str | Path | None) -> pd.DataFrame | None:
    col_map = {
        "above_50dma_pct": "sp500_above_50dma_pct", "pct_above_50dma": "sp500_above_50dma_pct", "50日均线上方比例": "sp500_above_50dma_pct",
        "above_200dma_pct": "sp500_above_200dma_pct", "pct_above_200dma": "sp500_above_200dma_pct", "200日均线上方比例": "sp500_above_200dma_pct",
        "advance_decline_line": "sp500_advance_decline_line", "ad_line": "sp500_advance_decline_line", "涨跌线": "sp500_advance_decline_line",
        "new_highs_new_lows": "sp500_new_highs_new_lows", "nhnl": "sp500_new_highs_new_lows", "新高新低差": "sp500_new_highs_new_lows",
    }
    return read_optional_csv(path, (
        "sp500_above_50dma_pct", "sp500_above_200dma_pct",
        "sp500_advance_decline_line", "sp500_new_highs_new_lows",
    ), "标普500市场宽度", col_map)


def merge_optional_market_data(
    market: pd.DataFrame,
    other: pd.DataFrame,
    max_staleness_days: int | None = None,
) -> pd.DataFrame:
    overlap = [col for col in other.columns if col != "date" and col in market.columns]
    other_for_merge = other.copy()
    marker_col = "__source_date"
    while marker_col in other_for_merge.columns or marker_col in market.columns:
        marker_col = f"_{marker_col}"
    other_for_merge[marker_col] = pd.to_datetime(other_for_merge["date"])
    merged = pd.merge_asof(
        market.sort_values("date"),
        other_for_merge.sort_values("date"),
        on="date",
        direction="backward",
        suffixes=("", "__new"),
    )
    if max_staleness_days is not None and marker_col in merged.columns:
        stale = (pd.to_datetime(merged["date"]) - pd.to_datetime(merged[marker_col])).dt.days > int(max_staleness_days)
        for col in other.columns:
            if col == "date":
                continue
            target_col = f"{col}__new" if col in overlap else col
            if target_col in merged.columns:
                merged.loc[stale.fillna(True), target_col] = np.nan
    for col in overlap:
        new_col = f"{col}__new"
        if new_col in merged.columns:
            merged[col] = merged[new_col].combine_first(merged[col])
            merged = merged.drop(columns=[new_col])
    if marker_col in merged.columns:
        merged = merged.drop(columns=[marker_col])
    return merged


# ── 社保基金持仓 ─────────────────────────────────────────────────────────────

def fetch_ssf_holdings(date: str) -> dict[str, object]:
    """获取单季度社保持仓汇总。date 格式 YYYYMMDD。"""
    import akshare as ak
    df = _with_retry(ak.stock_report_fund_hold, symbol="社保持仓", date=date, retries=1, timeout_sec=30, label=f"社保持仓{date}")
    increased = int((df["持股变化"] == "增仓").sum())
    decreased = int((df["持股变化"] == "减仓").sum())
    unchanged = int((df["持股变化"] == "不变").sum())
    return {
        "date": pd.Timestamp(f"{date[:4]}-{date[4:6]}-{date[6:8]}"),
        "total_value": float(df["持股市值"].sum()),
        "stock_count": len(df),
        "increased_count": increased,
        "decreased_count": decreased,
        "unchanged_count": unchanged,
    }


def fetch_ssf_stock_list(date: str | None = None) -> pd.DataFrame:
    """获取社保基金最新个股级持仓，返回 DataFrame。

    列: 股票代码, 股票简称, 持股变化, 持股市值, 持股数量
    用于与基金前十大重仓股比对重合度。
    """
    import akshare as ak
    import calendar

    if date is None:
        now = pd.Timestamp.now()
        q = (now.month - 1) // 3
        q_end_month = q * 3 + 3
        _, last_day = calendar.monthrange(now.year, q_end_month)
        date = f"{now.year}{q_end_month:02d}{last_day:02d}"

    from core.config import CACHE_DIR, CACHE_TTL_HOURS, DATA_DIR
    import json, time as _time

    cache_file = CACHE_DIR / f"ssf_stocks_{date}.json"
    if cache_file.exists():
        age_h = (_time.time() - cache_file.stat().st_mtime) / 3600
        if age_h < CACHE_TTL_HOURS * 24:  # 社保数据季度更新，缓存更久
            return pd.read_json(cache_file, dtype={"股票代码": str})

    df = _with_retry(ak.stock_report_fund_hold, symbol="社保持仓", date=date, retries=1, timeout_sec=30, label=f"社保个股{date}")
    if df is None or df.empty:
        return pd.DataFrame(columns=["股票代码", "股票简称", "持股变化", "持股市值"])

    out = df[["股票代码", "股票简称", "持股变化", "持股市值"]].copy()
    out["股票代码"] = out["股票代码"].astype(str).str.zfill(6)
    out["持股市值"] = pd.to_numeric(out["持股市值"], errors="coerce")

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    out.to_json(cache_file, orient="records", force_ascii=False)
    return out


def fetch_ssf_quarterly_series() -> pd.DataFrame:
    """获取最近 8 个季度的社保基金持仓汇总，返回季度时间序列。"""
    import calendar
    now = pd.Timestamp.now()
    quarters: list[str] = []
    q = (now.month - 1) // 3  # 0-indexed quarter we're in
    year = now.year
    for _ in range(8):
        q_end_month = q * 3 + 3
        _, last_day = calendar.monthrange(year, q_end_month)
        quarters.append(f"{year}{q_end_month:02d}{last_day:02d}")
        q -= 1
        if q < 0:
            q = 3
            year -= 1

    rows = []
    for date_str in quarters:
        try:
            row = fetch_ssf_holdings(date_str)
            rows.append(row)
        except Exception:
            pass
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows).sort_values("date").reset_index(drop=True)
    df["ssf_breadth"] = df["increased_count"] / (df["increased_count"] + df["decreased_count"]).replace(0, np.nan)
    df["ssf_value_change"] = df["total_value"].pct_change()
    return df


# ── 编排：获取全部市场数据 ───────────────────────────────────────────────────

def fetch_market_data(
    market_csv: str | Path | None = None,
    valuation_csv: str | Path | None = None,
    breadth_csv: str | Path | None = None,
    qdii_premium_csv: str | Path | None = None,
    fund_code: str | None = None,
    us_market_data_lag_days: int = DEFAULT_US_MARKET_DATA_LAG_DAYS,
    fx_data_lag_days: int = DEFAULT_FX_DATA_LAG_DAYS,
    local_data_lag_days: int = DEFAULT_LOCAL_DATA_LAG_DAYS,
    macro_data_lag_days: int = DEFAULT_MACRO_DATA_LAG_DAYS,
    shiller_data_lag_days: int = DEFAULT_SHILLER_DATA_LAG_DAYS,
    fast_daily: bool = False,
) -> pd.DataFrame:
    market = normalize_market_csv(market_csv)
    if market is not None:
        print(f"已并入本地市场数据：{len(market)} 条，{market_csv}")
        market = apply_availability_lag(market, local_data_lag_days)
    if market is None or "sp500_close" not in market.columns:
        try:
            sp500 = _with_retry(fetch_us_index_from_akshare, ".INX", retries=1, timeout_sec=45, label="SP500")
        except Exception as exc:
            try:
                sp500 = _with_retry(fetch_yfinance_ohlcv, "^GSPC", "sp500", retries=1, timeout_sec=45, label="SP500(yf)")
                sp500 = sp500.rename(columns={"sp500_high": "sp500_high_price", "sp500_low": "sp500_low_price"})
            except Exception as yf_exc:
                raise RuntimeError(f"标普500指数获取失败：AkShare: {exc}; yfinance: {yf_exc}") from yf_exc
        sp500 = apply_availability_lag(sp500, us_market_data_lag_days)
        market = sp500 if market is None else merge_optional_market_data(sp500, market)
    if fast_daily:
        print("快速日建议模式：跳过外部可选因子接口，缺失项使用中性分或本地 CSV。")
        try:
            valuation = normalize_sp500_valuation_csv(valuation_csv)
            if valuation is not None:
                valuation = apply_availability_lag(valuation, local_data_lag_days)
                market = merge_optional_market_data(market, valuation, max_staleness_days=95)
                print(f"已并入标普500估值数据：{len(valuation)} 条。")
        except Exception as exc:
            print(f"标普500估值 CSV 读取失败，估值项将使用可用数据或中性分：{exc}")
        try:
            breadth = normalize_sp500_breadth_csv(breadth_csv)
            if breadth is not None:
                breadth = apply_availability_lag(breadth, local_data_lag_days)
                market = merge_optional_market_data(market, breadth, max_staleness_days=7)
                print(f"已并入标普500市场宽度数据：{len(breadth)} 条。")
        except Exception as exc:
            print(f"标普500市场宽度 CSV 读取失败，宽度项将使用中性分：{exc}")
        local_premium = normalize_market_csv(qdii_premium_csv)
        if local_premium is not None and "qdii_premium_pct" in local_premium.columns:
            local_premium = apply_availability_lag(local_premium, local_data_lag_days)
            market = merge_optional_market_data(market, local_premium[["date", "qdii_premium_pct"]])
            print(f"已并入本地 QDII 溢价数据：{len(local_premium)} 条，{qdii_premium_csv}")
        return market
    if "dxy_close" not in market.columns:
        try:
            dxy = _with_retry(fetch_fred_series, "DTWEXBGS", "dxy_close", retries=2, timeout_sec=30, label="DXY(FRED)")
            dxy["dxy_source"] = "fred:DTWEXBGS"
            dxy = apply_availability_lag(dxy, macro_data_lag_days)
            market = merge_optional_market_data(market, dxy)
        except Exception as exc:
            try:
                dxy = _with_retry(fetch_global_index_from_akshare, "美元指数", "dxy", retries=1, timeout_sec=30, label="DXY(AK)")
                dxy = apply_availability_lag(dxy, us_market_data_lag_days)
                market = merge_optional_market_data(market, dxy)
            except Exception as ak_exc:
                try:
                    dxy = _with_retry(fetch_yfinance_ohlcv, "DX-Y.NYB", "dxy", retries=1, timeout_sec=30, label="DXY(yf)")
                    dxy = dxy[["date", "dxy_close"]].copy()
                    dxy["dxy_source"] = "yfinance:DX-Y.NYB"
                    dxy = apply_availability_lag(dxy, us_market_data_lag_days)
                    market = merge_optional_market_data(market, dxy)
                except Exception as yf_exc:
                    print(f"美元指数数据获取失败，DXY 指标将使用中性分：FRED: {exc}; AkShare: {ak_exc}; yfinance: {yf_exc}")
    if "vix_close" not in market.columns:
        try:
            vix = fetch_vix_from_cboe()
            vix = apply_availability_lag(vix, us_market_data_lag_days)
            market = merge_optional_market_data(market, vix)
        except Exception as exc:
            print(f"VIX 数据获取失败，VIX 指标将使用中性分：{exc}")
    if "us10y_yield" not in market.columns:
        try:
            us10y = _with_retry(fetch_fred_series, "DGS10", "us10y_yield", retries=2, timeout_sec=30, label="US10Y(FRED)")
            us10y = apply_availability_lag(us10y, macro_data_lag_days)
            market = merge_optional_market_data(market, us10y)
        except Exception as exc:
            try:
                us10y = _with_retry(fetch_us10y_from_akshare, retries=1, timeout_sec=30, label="US10Y(AK)")
                us10y = apply_availability_lag(us10y, macro_data_lag_days)
                market = merge_optional_market_data(market, us10y)
            except Exception as ak_exc:
                print(f"10年美债收益率获取失败，估值利率指标将使用中性分：FRED: {exc}; AkShare: {ak_exc}")
    if "us10y_real_yield" not in market.columns:
        try:
            real_yield = _with_retry(fetch_fred_series, "DFII10", "us10y_real_yield", retries=2, timeout_sec=30, label="TIPS(FRED)")
            real_yield = apply_availability_lag(real_yield, macro_data_lag_days)
            market = merge_optional_market_data(market, real_yield)
        except Exception as exc:
            print(f"10年 TIPS 实际利率获取失败，实际利率指标将使用中性分：{exc}")
    if "hy_credit_spread" not in market.columns:
        try:
            credit_spread = _with_retry(fetch_fred_series, "BAMLH0A0HYM2", "hy_credit_spread", retries=2, timeout_sec=30, label="信用利差(FRED)")
            credit_spread = apply_availability_lag(credit_spread, macro_data_lag_days)
            market = merge_optional_market_data(market, credit_spread)
        except Exception as exc:
            print(f"美股信用利差获取失败，信用利差指标将使用中性分：{exc}")
    if "usdcny" not in market.columns:
        try:
            usdcny = _with_retry(fetch_usdcny_from_akshare, retries=1, timeout_sec=30, label="USDCNY(AK)")
            usdcny = apply_availability_lag(usdcny, fx_data_lag_days)
            market = merge_optional_market_data(market, usdcny)
        except Exception as exc:
            try:
                usdcny = _with_retry(fetch_usdcny_from_boc, retries=1, timeout_sec=30, label="USDCNY(BOC)")
                usdcny = apply_availability_lag(usdcny, macro_data_lag_days)
                market = merge_optional_market_data(market, usdcny)
            except Exception as boc_exc:
                try:
                    usdcny = _with_retry(fetch_fred_series, "DEXCHUS", "usdcny", retries=1, timeout_sec=30, label="USDCNY(FRED)")
                    usdcny = apply_availability_lag(usdcny, macro_data_lag_days)
                    market = merge_optional_market_data(market, usdcny)
                except Exception as fred_exc:
                    print(f"美元人民币汇率获取失败，人民币计价指标将退化为美元计价：{exc}; BOC: {boc_exc}; FRED: {fred_exc}")
    missing_etfs = [col for col in ("rsp_close", "spy_close", "qqq_close") if col not in market.columns]
    if missing_etfs:
        try:
            etfs = [apply_availability_lag(_with_retry(fetch_us_etf_from_akshare, symbol, prefix, retries=1, timeout_sec=30, label=f"{symbol}(AK)"), us_market_data_lag_days) for symbol, prefix in (("RSP", "rsp"), ("SPY", "spy"), ("QQQ", "qqq"))]
        except Exception as exc:
            try:
                etfs = [apply_availability_lag(_with_retry(fetch_stooq_etf, symbol, prefix, retries=1, timeout_sec=30, label=f"{symbol}(Stooq)"), us_market_data_lag_days) for symbol, prefix in (("RSP.US", "rsp"), ("SPY.US", "spy"), ("QQQ.US", "qqq"))]
            except Exception as stooq_exc:
                try:
                    etfs = [apply_availability_lag(_with_retry(fetch_yfinance_ohlcv, symbol, prefix, retries=1, timeout_sec=30, label=f"{symbol}(yf)"), us_market_data_lag_days) for symbol, prefix in (("RSP", "rsp"), ("SPY", "spy"), ("QQQ", "qqq"))]
                except Exception as yf_exc:
                    print(f"RSP/SPY/QQQ ETF 数据获取失败，宽度和纳指相对强弱将使用中性分：AkShare: {exc}; Stooq: {stooq_exc}; yfinance: {yf_exc}")
                else:
                    for etf in etfs:
                        market = merge_optional_market_data(market, etf)
            else:
                for etf in etfs:
                    market = merge_optional_market_data(market, etf)
        else:
            for etf in etfs:
                market = merge_optional_market_data(market, etf)
    local_premium = normalize_market_csv(qdii_premium_csv)
    if local_premium is not None and "qdii_premium_pct" in local_premium.columns:
        local_premium = apply_availability_lag(local_premium, local_data_lag_days)
        market = merge_optional_market_data(market, local_premium[["date", "qdii_premium_pct"]])
        print(f"已并入本地 QDII 溢价数据：{len(local_premium)} 条，{qdii_premium_csv}")
    if fund_code:
        try:
            if "qdii_premium_pct" not in market.columns:
                qdii_premium = _with_retry(fetch_qdii_premium_from_jsl, fund_code, retries=1, timeout_sec=30, label="QDII溢价")
                qdii_premium = apply_availability_lag(qdii_premium, local_data_lag_days)
                market = merge_optional_market_data(market, qdii_premium)
                print(f"已并入集思录 QDII 溢价数据：{len(qdii_premium)} 条。")
        except Exception as exc:
            print(f"集思录 QDII 溢价数据获取失败，基金溢价项将使用中性分：{exc}")
    try:
        shiller = fetch_shiller_valuation()
        shiller = apply_availability_lag(shiller, shiller_data_lag_days)
        market = merge_optional_market_data(market, shiller, max_staleness_days=95)
        print(f"已自动并入 Shiller 标普500估值数据：{len(shiller)} 条。")
    except Exception as exc:
        print(f"Shiller 标普500估值获取失败，估值项将使用 CSV 或中性分：{exc}")
    try:
        valuation = normalize_sp500_valuation_csv(valuation_csv)
        if valuation is not None:
            valuation = apply_availability_lag(valuation, local_data_lag_days)
            market = merge_optional_market_data(market, valuation, max_staleness_days=95)
            print(f"已并入标普500估值数据：{len(valuation)} 条。")
    except Exception as exc:
        print(f"标普500估值 CSV 读取失败，估值项将使用可用数据或中性分：{exc}")
    try:
        breadth = normalize_sp500_breadth_csv(breadth_csv)
        if breadth is not None:
            breadth = apply_availability_lag(breadth, local_data_lag_days)
            market = merge_optional_market_data(market, breadth, max_staleness_days=7)
            print(f"已并入标普500市场宽度数据：{len(breadth)} 条。")
    except Exception as exc:
        print(f"标普500市场宽度 CSV 读取失败，宽度项将使用中性分：{exc}")
    if "ssf_breadth" not in market.columns:
        try:
            ssf = _with_retry(fetch_ssf_quarterly_series, retries=1, timeout_sec=60, label="社保持仓")
            if not ssf.empty:
                ssf = ssf[["date", "ssf_breadth", "ssf_value_change", "total_value", "stock_count"]].copy()
                ssf = apply_availability_lag(ssf, local_data_lag_days)
                market = merge_optional_market_data(market, ssf)
                print(f"已并入社保基金持仓数据：{len(ssf)} 个季度。")
        except Exception as exc:
            print(f"社保基金持仓数据获取失败，社保情绪因子将使用中性分：{exc}")
    if fund_code and "qdii_purity" not in market.columns:
        try:
            purity = _with_retry(fetch_qdii_purity, fund_code, retries=1, timeout_sec=30, label="QDII纯度")
            market["qdii_purity"] = purity
        except Exception as exc:
            print(f"QDII 纯度数据获取失败，纯度因子将使用中性分：{exc}")
    return market
