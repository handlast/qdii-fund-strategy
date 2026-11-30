"""Run the resumable, five-stage full3000 Laya report labeling pipeline."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock

from dotenv import load_dotenv
from filelock import FileLock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.report_pdf_cache import ReportPdfCacheError, ReportPdfTextCache  # noqa: E402
from scripts import label_laya_reports as labeling  # noqa: E402
from scripts.report_signal_daily import (  # noqa: E402
    PDF_CACHE_DIR,
    RAW_REPORTS_DIR,
    _write_text_atomic,
)

BASE_COUNT = 950
NEW_COUNT = 2050
FINAL_COUNT = 3000
BATCH_SIZE = 100
RISK_TARGET = 900
CATALYST_TARGET = 600
MODEL = labeling.TEACHER
API_COOLDOWN_SECONDS = 300
API_MAX_COOLDOWNS = 6
PDF_COOLDOWN_SECONDS = 600
PDF_MAX_COOLDOWNS = 3
PDF_DELAY_RANGE = (1.5, 3.0)
RISK_TERMS = (
    "由盈转亏",
    "亏损",
    "大幅下滑",
    "暴跌",
    "违约",
    "不及预期",
    "大跌",
    "退坡",
    "承压",
    "下调盈利预测",
)
CATALYST_TERMS = (
    "超预期",
    "同比大增",
    "翻倍",
    "涨价",
    "中标",
    "大单",
    "拐点",
    "产能出清",
    "上调盈利预测",
)
RISK_PATTERN = re.compile("|".join(map(re.escape, RISK_TERMS)))
CATALYST_PATTERN = re.compile("|".join(map(re.escape, CATALYST_TERMS)))
HISTORICAL_YEARS = {"2022", "2023", "2024", "2025"}
OUTAGE_ERRORS = {"HTTP 503", "HTTP 408", "ReadTimeout", "ConnectTimeout", "Timeout"}
PERMANENT_HTTP = {
    "HTTP 400",
    "HTTP 401",
    "HTTP 402",
    "HTTP 403",
    "HTTP 404",
    "HTTP 422",
}
QUALITY_FAILURE_MARKERS = (
    "正文不足 100 字",
    "摘录混入乱码、联系人信息或历史研报目录",
    "first page has no extractable body",
    "first page contains no extractable body text",
    "first page has no pages",
    "cannot extract report PDF text",
    "report PDF exceeds the configured size limit",
)


class SourceBlocked(RuntimeError):
    pass


class ApiBlocked(RuntimeError):
    pass


class FatalLabelError(RuntimeError):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def append_jsonl(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8")
    with path.open("ab", buffering=0) as handle:
        if handle.write(line) != len(line):
            raise OSError("short JSONL write")
        os.fsync(handle.fileno())


def write_bytes_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
        temp_path = Path(handle.name)
    os.replace(temp_path, path)


def append_progress_log(path: Path, record: dict) -> None:
    line = json.dumps(record, ensure_ascii=False) + "\n"
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line)
        handle.flush()
        os.fsync(handle.fileno())


def is_quality_failure(message: str) -> bool:
    return any(marker in message for marker in QUALITY_FAILURE_MARKERS)


def load_quality_skips(path: Path) -> set[str]:
    skipped = set()
    if not path.exists():
        return skipped
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            report_id = json.loads(line).get("report_id")
        except (ValueError, TypeError):
            continue
        if isinstance(report_id, str) and report_id:
            skipped.add(report_id)
    return skipped


def valid_cached_body(record: dict) -> bool:
    body = record.get("excerpt")
    if not isinstance(body, str):
        return False
    body = body.strip()[: labeling.EXCERPT_CHARS]
    return (
        record.get("cache_version") == labeling.CACHE_VERSION
        and len("".join(body.split())) >= 100
        and not labeling.NON_BODY.search(body)
    )


def load_valid_cache(cache_dir: Path) -> dict[str, dict]:
    records = {}
    for path in sorted(cache_dir.glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            continue
        report_id = record.get("report_id") if isinstance(record, dict) else None
        if isinstance(report_id, str) and report_id and valid_cached_body(record):
            records[report_id] = record
    return records


def matched_terms(row: dict, pattern: re.Pattern[str], cache: dict[str, dict]) -> tuple:
    title_terms = sorted(set(pattern.findall(row["title"])))
    cached = cache.get(row["report_id"])
    body_terms = []
    if cached is not None:
        body_terms = sorted(
            set(pattern.findall(cached["excerpt"][: labeling.EXCERPT_CHARS]))
        )
    return title_terms, body_terms


def priority_order(rows: list[dict], terms: tuple[str, ...], seed: int) -> list[dict]:
    priorities = {term: index for index, term in enumerate(terms)}
    rng = random.Random(seed)
    rng.shuffle(rows)
    rows.sort(
        key=lambda row: (
            min(priorities[term] for term in row["matched_keywords"]),
            0 if row.get("keyword_source") == "title" else 1,
        )
    )
    return rows


def build_candidate_plan(*, reports_dir: Path, cache_dir: Path, seed: int) -> dict:
    base_dir = ROOT / "reports" / "laya_finetune" / "full950"
    base_manifest = json.loads((base_dir / "sample.json").read_text(encoding="utf-8"))
    if (
        base_manifest.get("profile", {}).get("prompt") != labeling.PROMPT
        or base_manifest.get("profile", {}).get("cache_version")
        != labeling.CACHE_VERSION
        or len(base_manifest.get("rows", [])) != BASE_COUNT
    ):
        raise ValueError("full950 的提示词、缓存版本或样本数与当前实现不一致")

    base_rows = labeling.load_fixed_sample(base_dir / "sample.json", BASE_COUNT)
    base_ids = {row["report_id"] for row in base_rows}
    base_bodies = {labeling.normalized_excerpt(row["excerpt"]) for row in base_rows}
    cache_records = load_valid_cache(cache_dir)
    warnings = []
    groups = labeling.collect_candidates(reports_dir, warnings)
    by_id = {row["report_id"]: row for rows in groups.values() for row in rows}
    if len(by_id) != sum(len(rows) for rows in groups.values()):
        raise ValueError("研报 ID 在原始库中不唯一")

    risk_rows = []
    catalyst_rows = []
    for report_id, row in by_id.items():
        if report_id in base_ids:
            continue
        title_risk, body_risk = matched_terms(row, RISK_PATTERN, cache_records)
        if title_risk or body_risk:
            risk_rows.append(
                dict(
                    row,
                    sampling_group="strong_negative",
                    keyword_source="title" if title_risk else "excerpt",
                    matched_keywords=title_risk or body_risk,
                )
            )
            continue
        title_catalyst, body_catalyst = matched_terms(
            row, CATALYST_PATTERN, cache_records
        )
        if title_catalyst or body_catalyst:
            catalyst_rows.append(
                dict(
                    row,
                    sampling_group="strong_catalyst",
                    keyword_source="title" if title_catalyst else "excerpt",
                    matched_keywords=title_catalyst or body_catalyst,
                )
            )

    risk_ids = {row["report_id"] for row in risk_rows}
    catalyst_ids = {row["report_id"] for row in catalyst_rows}
    base_industry_counts = Counter(row["sw_name"] for row in base_rows)
    balanced_rows = []
    for report_id, row in by_id.items():
        if report_id in base_ids or report_id in risk_ids or report_id in catalyst_ids:
            continue
        balanced_rows.append(row)

    risk_rows = priority_order(risk_rows, RISK_TERMS, seed)
    catalyst_rows = priority_order(catalyst_rows, CATALYST_TERMS, seed + 1)
    rng = random.Random(seed + 2)
    rng.shuffle(balanced_rows)
    balanced_rows.sort(
        key=lambda row: (
            0 if row["report_id"] in cache_records else 1,
            0 if row["published_at"][:4] in HISTORICAL_YEARS else 1,
            base_industry_counts.get(row["sw_name"], 0),
            row["sw_name"],
        )
    )

    return {
        "base_dir": base_dir,
        "base_rows": base_rows,
        "base_ids": base_ids,
        "base_bodies": base_bodies,
        "cache_records": cache_records,
        "risk_rows": risk_rows,
        "catalyst_rows": catalyst_rows,
        "balanced_rows": balanced_rows,
        "risk_ids": risk_ids,
        "catalyst_ids": catalyst_ids,
        "candidate_count": len(by_id),
        "warnings": warnings,
    }


def materialize(
    cache: ReportPdfTextCache,
    row: dict,
    guard: SourceGuard,
    *,
    delay_rng: random.Random,
) -> tuple[dict | None, str | None]:
    report_id = row["report_id"]
    cached_hint = report_id in guard.cache_ids
    try:
        cached, from_cache = cache.get(report_id)
        if not from_cache:
            guard.success(downloaded=True)
        else:
            guard.success(downloaded=False)
        body = cached["excerpt"].strip()[: labeling.EXCERPT_CHARS]
        if len("".join(body.split())) < 100:
            return None, f"{report_id}: 正文不足 100 字"
        if labeling.NON_BODY.search(body):
            return None, f"{report_id}: 摘录混入乱码、联系人信息或历史研报目录"
        return dict(row, excerpt=body, source_url=cached["source_url"]), None
    except (OSError, ValueError, ReportPdfCacheError) as exc:
        message = str(exc)
        if not is_quality_failure(message):
            guard.failure(row, message)
        return None, f"{report_id}: {message}"
    finally:
        if not cached_hint:
            time.sleep(delay_rng.uniform(*PDF_DELAY_RANGE))


class SourceGuard:
    def __init__(
        self,
        *,
        output_dir: Path,
        cache_ids: set[str],
        sleep=time.sleep,
        logger=print,
    ) -> None:
        self.output_dir = output_dir
        self.cache_ids = cache_ids
        self.sleep = sleep
        self.logger = logger
        self.consecutive_failures = 0
        self.cooldowns = 0
        self.cache_hits = 0
        self.downloads = 0
        self.failures = 0

    def success(self, *, downloaded: bool) -> None:
        self.consecutive_failures = 0
        if downloaded:
            self.downloads += 1
        else:
            self.cache_hits += 1

    def failure(self, row: dict, error: str) -> None:
        self.failures += 1
        self.consecutive_failures += 1
        append_jsonl(
            self.output_dir / "download_failures.jsonl",
            {
                "created_at": utc_now(),
                "report_id": row["report_id"],
                "sampling_group": row["sampling_group"],
                "error": error,
            },
        )
        self.logger(f"PDF 下载失败 {row['report_id']}: {error}")
        if self.consecutive_failures < 5:
            return
        self.consecutive_failures = 0
        self.cooldowns += 1
        if self.cooldowns > PDF_MAX_COOLDOWNS:
            self._write_blocked(error)
            raise SourceBlocked(
                f"连续下载失败，已完成 {PDF_MAX_COOLDOWNS} 轮 10 分钟冷却"
            )
        self.logger(
            f"连续下载失败 5 次，进入第 {self.cooldowns}/{PDF_MAX_COOLDOWNS} "
            "轮 10 分钟冷却"
        )
        self.sleep(PDF_COOLDOWN_SECONDS)

    def _write_blocked(self, error: str) -> None:
        _write_text_atomic(
            self.output_dir / "source_blocked.json",
            json.dumps(
                {
                    "created_at": utc_now(),
                    "status": "source_download_blocked",
                    "error": error,
                    "cooldowns": self.cooldowns,
                    "downloads": self.downloads,
                    "cache_hits": self.cache_hits,
                    "failures": self.failures,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
        )


class ApiGuard:
    def __init__(self, *, cooldown_seconds=API_COOLDOWN_SECONDS, sleep=time.sleep):
        self.cooldown_seconds = cooldown_seconds
        self.sleep = sleep
        self.streak = 0
        self.paused = False
        self.cooldowns = 0
        self._lock = Lock()

    def event(self, event: str | None = None) -> bool:
        with self._lock:
            if event is not None:
                self.streak = self.streak + 1 if event in OUTAGE_ERRORS else 0
                if event not in OUTAGE_ERRORS:
                    self.cooldowns = 0
                if self.streak > 10:
                    self.paused = True
            return self.paused

    def cool_down(self) -> None:
        with self._lock:
            self.cooldowns += 1
            if self.cooldowns > API_MAX_COOLDOWNS:
                raise ApiBlocked(
                    f"API 连续中断，已完成 {API_MAX_COOLDOWNS} 轮 5 分钟冷却"
                )
            round_number = self.cooldowns
            self.streak = 0
            self.paused = False
        print(
            f"API 连续 11 次 503/超时，进入第 {round_number}/"
            f"{API_MAX_COOLDOWNS} 轮 5 分钟冷却",
            flush=True,
        )
        self.sleep(self.cooldown_seconds)


def batch_paths(output_dir: Path) -> list[Path]:
    return sorted((output_dir / "batch_manifests").glob("batch_*.json"))


def load_batches(output_dir: Path) -> list[dict]:
    batches = []
    for expected, path in enumerate(batch_paths(output_dir), start=1):
        batch = json.loads(path.read_text(encoding="utf-8"))
        if batch.get("batch") != expected:
            raise ValueError(f"批次编号不连续: {path.name}")
        batches.append(batch)
    return batches


def merge_batch_rows_into_plan(plan: dict, batches: list[dict]) -> None:
    phase_fields = {
        "strong_negative": ("risk_rows", "risk_ids"),
        "strong_catalyst": ("catalyst_rows", "catalyst_ids"),
        "cross_year_balance": ("balanced_rows", None),
    }
    for phase, (rows_field, ids_field) in phase_fields.items():
        rows = plan[rows_field]
        seen_ids = {row["report_id"] for row in rows}
        for batch in batches:
            if batch["phase"] != phase:
                continue
            for row in batch["rows"]:
                if row["report_id"] not in seen_ids:
                    rows.append(row)
                    seen_ids.add(row["report_id"])
        if ids_field is not None:
            plan[ids_field] = seen_ids
    plan["risk_phase_complete"] = any(
        batch["phase"] != "strong_negative" for batch in batches
    )


def candidate_inventory_snapshot(output_dir: Path, plan: dict) -> dict:
    path = output_dir / "inventory.json"
    if path.is_file():
        inventory = json.loads(path.read_text(encoding="utf-8"))
        return {
            "strong_negative": inventory["strong_negative"]["combined_candidates"],
            "strong_catalyst": inventory["strong_catalyst"]["combined_candidates"],
            "balanced_after_keyword_exclusion": len(plan["balanced_rows"]),
        }
    return {
        "strong_negative": len(plan["risk_rows"]),
        "strong_catalyst": len(plan["catalyst_rows"]),
        "balanced_after_keyword_exclusion": len(plan["balanced_rows"]),
    }


def cumulative_source_metrics(output_dir: Path) -> dict:
    totals = {"cache_hits": 0, "downloads": 0, "failures": 0}
    for key in totals:
        previous = 0
        for path in batch_paths(output_dir):
            batch = json.loads(path.read_text(encoding="utf-8"))
            for metrics in (
                batch.get("source_metrics"),
                batch.get("replacement_source_metrics"),
            ):
                if metrics is None:
                    continue
                value = metrics[key]
                totals[key] += value if value < previous else value - previous
                previous = value
    return totals


def observed_cooldown_metrics(output_dir: Path) -> dict:
    logs = [
        path.read_text(encoding="utf-8", errors="replace")
        for path in output_dir.glob("run*.stdout.log")
    ]
    api_rounds = [
        int(match.group(1))
        for text in logs
        for match in re.finditer(r"进入第 (\d+)/\d+ 轮 5 分钟冷却", text)
    ]
    return {
        "api_cooldowns": sum(text.count("API 连续 11 次") for text in logs),
        "api_max_round_observed": max(api_rounds, default=0),
        "source_cooldowns": sum(text.count("连续下载失败 5 次") for text in logs),
    }


def aggregate_run_telemetry(output_dir: Path) -> dict:
    source = cumulative_source_metrics(output_dir)
    cooldowns = observed_cooldown_metrics(output_dir)
    return {
        "download": {
            **source,
            "cooldowns": cooldowns["source_cooldowns"],
            "metric_scope": "all resumed runs, reconstructed from batch manifests",
        },
        "api": {
            "cooldowns": cooldowns["api_cooldowns"],
            "max_round_observed": cooldowns["api_max_round_observed"],
            "workers": 3,
            "read_timeout_seconds": 60,
            "backoff_seconds": [5, 15, 30],
            "cooldown_seconds": API_COOLDOWN_SECONDS,
            "metric_scope": "all resumed runs, counted from run stdout logs",
        },
    }


def validate_batches(batches: list[dict], plan: dict) -> None:
    pool_by_group = {
        "strong_negative": {row["report_id"] for row in plan["risk_rows"]},
        "strong_catalyst": {row["report_id"] for row in plan["catalyst_rows"]},
        "cross_year_balance": {row["report_id"] for row in plan["balanced_rows"]},
    }
    seen_ids = set(plan["base_ids"])
    seen_bodies = set(plan["base_bodies"])
    phase_order = {
        "strong_negative": 0,
        "strong_catalyst": 1,
        "cross_year_balance": 2,
    }
    last_phase = 0
    for batch in batches:
        phase = batch["phase"]
        if phase_order[phase] < last_phase:
            raise ValueError("批次没有严格遵守强利空→强催化→均衡的优先级")
        last_phase = phase_order[phase]
        for row in batch["rows"]:
            report_id = row["report_id"]
            if report_id not in pool_by_group[phase]:
                raise ValueError(f"批次样本不在所属候选池: {report_id}")
            if report_id in seen_ids:
                raise ValueError(f"跨批次研报 ID 重复: {report_id}")
            body = labeling.normalized_excerpt(row["excerpt"])
            if body in seen_bodies:
                raise ValueError(f"跨批次正文重复: {report_id}")
            seen_ids.add(report_id)
            seen_bodies.add(body)


def build_batch(
    *,
    pool: list[dict],
    phase: str,
    need: int,
    attempted_ids: set[str],
    used_ids: set[str],
    used_bodies: set[str],
    cache: ReportPdfTextCache,
    source_guard: SourceGuard,
    delay_rng: random.Random,
    quality_skips_path: Path,
    permanent_skips: set[str],
) -> tuple[list[dict], list[str], dict]:
    rows = []
    attempted = []
    for pool_row in pool:
        row = dict(pool_row, sampling_group=phase)
        report_id = row["report_id"]
        if report_id in attempted_ids or report_id in used_ids:
            continue
        if report_id in permanent_skips:
            attempted_ids.add(report_id)
            attempted.append(report_id)
            continue
        attempted_ids.add(report_id)
        attempted.append(report_id)
        candidate, failure = materialize(cache, row, source_guard, delay_rng=delay_rng)
        if failure:
            print(f"跳过 {failure}", flush=True)
            if is_quality_failure(failure):
                permanent_skips.add(report_id)
                append_jsonl(
                    quality_skips_path,
                    {
                        "created_at": utc_now(),
                        "report_id": report_id,
                        "sampling_group": row["sampling_group"],
                        "reason": failure,
                    },
                )
            continue
        body = labeling.normalized_excerpt(candidate["excerpt"])
        if body in used_bodies:
            print(f"跳过 {report_id}: 归一化正文重复", flush=True)
            permanent_skips.add(report_id)
            append_jsonl(
                quality_skips_path,
                {
                    "created_at": utc_now(),
                    "report_id": report_id,
                    "sampling_group": row["sampling_group"],
                    "reason": "归一化正文重复",
                },
            )
            continue
        used_ids.add(report_id)
        used_bodies.add(body)
        rows.append(candidate)
        if len(rows) % 10 == 0:
            print(
                f"{phase} 合格正文 {len(rows)}/{need}，已检查 {len(attempted)} 篇",
                flush=True,
            )
        if len(rows) == need:
            break
    return (
        rows,
        attempted,
        {
            "cache_hits": source_guard.cache_hits,
            "downloads": source_guard.downloads,
            "failures": source_guard.failures,
        },
    )


def save_batch(output_dir: Path, batch: dict) -> Path:
    directory = output_dir / "batch_manifests"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"batch_{batch['batch']:04d}.json"
    _write_text_atomic(path, json.dumps(batch, ensure_ascii=False, indent=2) + "\n")
    return path


def label_batch(
    *,
    batch: dict,
    labels_path: Path,
    expected_rows: list[dict],
    key: str,
    api_guard: ApiGuard,
) -> dict:
    completed = labeling.load_checkpoint(labels_path, expected_rows)
    pending = [row for row in batch["rows"] if row["report_id"] not in completed]
    batch_ids = {row["report_id"] for row in batch["rows"]}
    if not pending:
        return {"new": 0, "completed": len(batch_ids), "failed_ids": []}

    failures = {}
    warnings = []
    with labels_path.open("ab", buffering=0) as handle:

        def save(row: dict, result) -> None:
            nonlocal completed
            record, attempts = result
            warnings.extend(f"{row['report_id']}: {error}" for error in attempts)
            if record is None:
                failures[row["report_id"]] = attempts
                print(f"API 标注失败 {row['report_id']} {attempts}", flush=True)
                return
            line = (json.dumps(record, ensure_ascii=False) + "\n").encode("utf-8")
            if handle.write(line) != len(line):
                raise OSError("JSONL 短写入")
            os.fsync(handle.fileno())
            completed[row["report_id"]] = record
            failures.pop(row["report_id"], None)
            print(
                f"已落盘 {len(completed)}/{len(expected_rows)} {row['report_id']}",
                flush=True,
            )

        def dispatch(rows: list[dict]) -> None:
            if not rows:
                return
            first, *rest = rows
            save(first, labeling.request_label(first, key, outage=api_guard.event))
            if api_guard.event() or PERMANENT_HTTP.intersection(
                failures.get(first["report_id"], [])[-1:]
            ):
                return
            with ThreadPoolExecutor(max_workers=3) as pool:
                backlog = iter(rest[3:])
                futures = {
                    pool.submit(
                        labeling.request_label,
                        row,
                        key,
                        outage=api_guard.event,
                    ): row
                    for row in rest[:3]
                }
                while futures:
                    finished, _ = wait(futures, return_when=FIRST_COMPLETED)
                    for future in finished:
                        row = futures.pop(future)
                        save(row, future.result())
                    if not api_guard.event():
                        for _ in finished:
                            row = next(backlog, None)
                            if row is not None:
                                futures[
                                    pool.submit(
                                        labeling.request_label,
                                        row,
                                        key,
                                        outage=api_guard.event,
                                    )
                                ] = row

        no_progress = 0
        while pending:
            before = len(completed)
            dispatch(pending)
            pending = [
                row for row in batch["rows"] if row["report_id"] not in completed
            ]
            if not pending:
                break
            if len(completed) > before:
                no_progress = 0
            else:
                no_progress += 1
            permanent = {
                error
                for report_id in (row["report_id"] for row in pending)
                for error in failures.get(report_id, [])[-1:]
                if error in PERMANENT_HTTP
            }
            if permanent:
                raise FatalLabelError(f"API 永久错误: {sorted(permanent)}")
            if api_guard.event():
                api_guard.cool_down()
            elif no_progress >= 12:
                return {
                    "new": 0,
                    "completed": len(batch_ids),
                    "failed_ids": [row["report_id"] for row in pending],
                }
    return {
        "new": len(batch_ids),
        "completed": len(completed),
        "failed_ids": [],
    }


def repair_batch(
    *,
    batch: dict,
    failed_ids: list[str],
    batches: list[dict],
    plan: dict,
    labels_path: Path,
    cache: ReportPdfTextCache,
    source_guard: SourceGuard,
    delay_rng: random.Random,
    quality_skips_path: Path,
    permanent_skips: set[str],
) -> list[dict]:
    failed = set(failed_ids)
    if not failed:
        return []
    for row in batch["rows"]:
        if row["report_id"] not in failed:
            continue
        permanent_skips.add(row["report_id"])
        append_jsonl(
            quality_skips_path,
            {
                "created_at": utc_now(),
                "report_id": row["report_id"],
                "sampling_group": row["sampling_group"],
                "reason": "模型连续 12 轮未通过既有标注校验，替换同组候选",
            },
        )

    all_rows = [
        row
        for item in batches
        for row in item["rows"]
        if row["report_id"] not in failed
    ]
    used_ids = set(plan["base_ids"]) | {row["report_id"] for row in all_rows}
    used_bodies = set(plan["base_bodies"]) | {
        labeling.normalized_excerpt(row["excerpt"]) for row in all_rows
    }
    attempted_ids = {
        report_id for item in batches for report_id in item["attempted_ids"]
    }
    pool_by_group = {
        "strong_negative": plan["risk_rows"],
        "strong_catalyst": plan["catalyst_rows"],
        "cross_year_balance": plan["balanced_rows"],
    }
    replacements, attempted, metrics = build_batch(
        pool=pool_by_group[batch["phase"]],
        phase=batch["phase"],
        need=len(failed),
        attempted_ids=attempted_ids,
        used_ids=used_ids,
        used_bodies=used_bodies,
        cache=cache,
        source_guard=source_guard,
        delay_rng=delay_rng,
        quality_skips_path=quality_skips_path,
        permanent_skips=permanent_skips,
    )
    shortfall = len(failed) - len(replacements)
    batch["rows"] = [
        row for row in batch["rows"] if row["report_id"] not in failed
    ] + replacements
    batch["attempted_ids"].extend(attempted)
    batch["attempted_count"] = len(batch["attempted_ids"])
    batch["model_replacements"] = batch.get("model_replacements", 0) + len(failed)
    batch["replacement_source_metrics"] = metrics
    if shortfall:
        batch["replacement_shortfall"] = (
            batch.get("replacement_shortfall", 0) + shortfall
        )
    save_batch(labels_path.parent, batch)
    print(
        f"批次 {batch['batch']} 处理 {len(failed)} 篇模型格式失败候选："
        f"替换 {len(replacements)} 篇，移除 {shortfall} 篇",
        flush=True,
    )
    return replacements


def year_of(row: dict) -> str:
    value = str(row.get("published_at") or "")
    return value[:4] if len(value) >= 4 else "unknown"


def distribution(records: list[dict]) -> dict:
    scores = Counter(row["label"]["evidence_score"] for row in records)
    trends = Counter(row["label"]["trend_direction"] for row in records)
    risks = sum(row["label"]["risk_alert"] for row in records)
    industries = Counter(row["sw_name"] for row in records)
    years = Counter(year_of(row) for row in records)
    return {
        "count": len(records),
        "evidence_score": {str(i): scores[i] for i in range(1, 6)},
        "trend_direction": {trend: trends[trend] for trend in labeling.TRENDS},
        "risk_alert": {"true": risks, "false": len(records) - risks},
        "risk_rate": risks / len(records) if records else None,
        "year_counts": dict(sorted(years.items())),
        "industry_counts": dict(industries.most_common()),
        "industry_count": len(industries),
    }


def progress_snapshot(
    *,
    output_dir: Path,
    base_records: list[dict],
    new_records: list[dict],
    batches: list[dict],
    source_guard: SourceGuard,
    api_guard: ApiGuard,
    status: str,
    telemetry: dict | None = None,
) -> dict:
    by_group = {}
    for group in (
        "strong_negative",
        "strong_catalyst",
        "cross_year_balance",
    ):
        records = [row for row in new_records if row["sampling_group"] == group]
        by_group[group] = distribution(records)
    result = {
        "status": status,
        "created_at": utc_now(),
        "base_completed": len(base_records),
        "new_completed": len(new_records),
        "final_completed": len(base_records) + len(new_records),
        "remaining": max(0, FINAL_COUNT - len(base_records) - len(new_records)),
        "batch_count": len(batches),
        "new_by_group": by_group,
        "new_years": dict(sorted(Counter(year_of(row) for row in new_records).items())),
        "new_industry_count": len({row["sw_name"] for row in new_records}),
        "download": telemetry["download"]
        if telemetry
        else {
            "cache_hits": source_guard.cache_hits,
            "downloads": source_guard.downloads,
            "failures": source_guard.failures,
            "cooldowns": source_guard.cooldowns,
        },
        "api": {
            "outage_streak": api_guard.streak,
            "cooldowns": telemetry["api"]["cooldowns"]
            if telemetry
            else api_guard.cooldowns,
            "max_round_observed": telemetry["api"]["max_round_observed"]
            if telemetry
            else api_guard.cooldowns,
        },
    }
    _write_text_atomic(
        output_dir / "progress.json",
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
    )
    append_progress_log(output_dir / "progress.log", result)
    return result


def write_partial_sample(
    output_dir: Path, base_rows: list[dict], new_rows: list[dict]
) -> None:
    manifest = {
        "profile": {
            "count": FINAL_COUNT,
            "base_count": BASE_COUNT,
            "new_count": NEW_COUNT,
            "model": MODEL,
            "prompt_sha256": hashlib.sha256(
                labeling.PROMPT.encode("utf-8")
            ).hexdigest(),
            "cache_version": labeling.CACHE_VERSION,
            "excerpt_chars": labeling.EXCERPT_CHARS,
            "batch_size": BATCH_SIZE,
        },
        "rows": base_rows + new_rows,
    }
    _write_text_atomic(
        output_dir / "sample.partial.json",
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
    )


def choose_phase(
    *,
    plan: dict,
    attempted_ids: set[str],
    new_rows: list[dict],
) -> tuple[str, list[dict], int]:
    risk_attempted = (
        plan.get("risk_phase_complete", False) or plan["risk_ids"] <= attempted_ids
    )
    catalyst_rows = [
        row for row in new_rows if row["sampling_group"] == "strong_catalyst"
    ]
    if not risk_attempted:
        return "strong_negative", plan["risk_rows"], BATCH_SIZE
    if len(catalyst_rows) < CATALYST_TARGET:
        return (
            "strong_catalyst",
            plan["catalyst_rows"],
            min(BATCH_SIZE, CATALYST_TARGET - len(catalyst_rows)),
        )
    remaining = NEW_COUNT - len(new_rows)
    return "cross_year_balance", plan["balanced_rows"], min(BATCH_SIZE, remaining)


def balance_target(*, negative_accepted: int, catalyst_accepted: int) -> int:
    return NEW_COUNT - negative_accepted - catalyst_accepted


def finalize(
    *,
    output_dir: Path,
    base_rows: list[dict],
    new_rows: list[dict],
    completed: dict[str, dict],
    batches: list[dict],
    plan: dict,
    source_guard: SourceGuard,
    api_guard: ApiGuard,
) -> None:
    rows = base_rows + new_rows
    records = [completed[row["report_id"]] for row in rows]
    if len(rows) != FINAL_COUNT or len(records) != FINAL_COUNT:
        raise ValueError("最终样本或标签数量不是 3,000")
    if len({row["report_id"] for row in rows}) != FINAL_COUNT:
        raise ValueError("最终样本存在研报 ID 重复")
    bodies = {labeling.normalized_excerpt(row["excerpt"]) for row in rows}
    if len(bodies) != FINAL_COUNT:
        raise ValueError("最终样本存在归一化正文重复")

    write_partial_sample(output_dir, base_rows, new_rows)
    write_bytes_atomic(
        output_dir / "sample.json", (output_dir / "sample.partial.json").read_bytes()
    )
    base_records = records[:BASE_COUNT]
    new_records = records[BASE_COUNT:]
    groups = {
        group: distribution(
            [row for row in new_records if row["sampling_group"] == group]
        )
        for group in (
            "strong_negative",
            "strong_catalyst",
            "cross_year_balance",
        )
    }
    telemetry = aggregate_run_telemetry(output_dir)
    summary = {
        "research_only": True,
        "model": MODEL,
        "prompt_sha256": hashlib.sha256(labeling.PROMPT.encode("utf-8")).hexdigest(),
        "cache_version": labeling.CACHE_VERSION,
        "excerpt_chars": labeling.EXCERPT_CHARS,
        "counts": {
            "original_950": len(base_records),
            "new_2050": len(new_records),
            "final_3000": len(records),
        },
        "distributions": {
            "original_950": distribution(base_records),
            "new_2050": distribution(new_records),
            "new_groups": groups,
            "final_3000": distribution(records),
        },
        "requested_groups": {
            "strong_negative_candidates_attempted": len(
                {
                    report_id
                    for batch in batches
                    if batch["phase"] == "strong_negative"
                    for report_id in batch["attempted_ids"]
                }
            ),
            "strong_negative_accepted": groups["strong_negative"]["count"],
            "strong_catalyst_target": CATALYST_TARGET,
            "strong_catalyst_accepted": groups["strong_catalyst"]["count"],
            "cross_year_balance_target": balance_target(
                negative_accepted=groups["strong_negative"]["count"],
                catalyst_accepted=groups["strong_catalyst"]["count"],
            ),
            "cross_year_balance_accepted": groups["cross_year_balance"]["count"],
        },
        "download": telemetry["download"],
        "api": telemetry["api"],
        "batch_count": len(batches),
        "train_validation_split_created": False,
        "candidate_inventory": {
            key: value
            for key, value in candidate_inventory_snapshot(output_dir, plan).items()
        },
        "warnings": plan["warnings"],
    }
    _write_text_atomic(
        output_dir / "summary.json",
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
    )
    _write_text_atomic(
        output_dir / "sampling_report.json",
        json.dumps(
            {
                "created_at": utc_now(),
                "status": "complete",
                "priority_order": [
                    "strong_negative",
                    "strong_catalyst",
                    "cross_year_balance",
                ],
                "batch_size": BATCH_SIZE,
                "counts": summary["counts"],
                "distributions": summary["distributions"],
                "requested_groups": summary["requested_groups"],
                "industry_count": summary["distributions"]["final_3000"][
                    "industry_count"
                ],
                "train_validation_split_created": False,
                "research_only": True,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
    )
    progress_snapshot(
        output_dir=output_dir,
        base_records=base_records,
        new_records=new_records,
        batches=batches,
        source_guard=source_guard,
        api_guard=api_guard,
        status="complete",
        telemetry=telemetry,
    )


def run(args: argparse.Namespace, key: str) -> int:
    output_dir = args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    plan = build_candidate_plan(
        reports_dir=args.reports_dir,
        cache_dir=args.cache_dir,
        seed=args.seed,
    )
    batches = load_batches(output_dir)
    merge_batch_rows_into_plan(plan, batches)
    inventory_counts = candidate_inventory_snapshot(output_dir, plan)
    _write_text_atomic(
        output_dir / "run_config.json",
        json.dumps(
            {
                "created_at": utc_now(),
                "model": MODEL,
                "prompt_sha256": hashlib.sha256(
                    labeling.PROMPT.encode("utf-8")
                ).hexdigest(),
                "cache_version": labeling.CACHE_VERSION,
                "excerpt_chars": labeling.EXCERPT_CHARS,
                "counts": {
                    "base": BASE_COUNT,
                    "new": NEW_COUNT,
                    "final": FINAL_COUNT,
                },
                "quota": {
                    "strong_negative_candidate_attempts": inventory_counts[
                        "strong_negative"
                    ],
                    "strong_catalyst": CATALYST_TARGET,
                    "cross_year_balance_planned_if_all_negative_candidates_accepted": (
                        NEW_COUNT
                        - inventory_counts["strong_negative"]
                        - CATALYST_TARGET
                    ),
                },
                "pdf_download": {
                    "serial": True,
                    "delay_seconds": list(PDF_DELAY_RANGE),
                    "failure_streak_cooldown": 5,
                    "cooldown_seconds": PDF_COOLDOWN_SECONDS,
                    "max_cooldowns": PDF_MAX_COOLDOWNS,
                },
                "api": {
                    "workers": 3,
                    "read_timeout_seconds": 60,
                    "backoff_seconds": [5, 15, 30],
                    "cooldown_seconds": API_COOLDOWN_SECONDS,
                    "max_cooldowns": API_MAX_COOLDOWNS,
                },
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
    )
    print(
        json.dumps(
            {
                "risk_candidates": inventory_counts["strong_negative"],
                "catalyst_candidates": inventory_counts["strong_catalyst"],
                "balanced_candidates": len(plan["balanced_rows"]),
                "valid_cached_pdfs": len(plan["cache_records"]),
            },
            ensure_ascii=False,
        ),
        flush=True,
    )

    labels_path = output_dir / "labels.jsonl"
    if not labels_path.exists():
        write_bytes_atomic(
            labels_path, (plan["base_dir"] / "labels.jsonl").read_bytes()
        )
    validate_batches(batches, plan)
    new_rows = [row for batch in batches for row in batch["rows"]]
    expected_rows = plan["base_rows"] + new_rows
    completed = labeling.load_checkpoint(labels_path, expected_rows)
    invalid = set(completed) - {row["report_id"] for row in expected_rows}
    if invalid:
        raise ValueError(f"labels.jsonl 存在抽样清单外记录: {sorted(invalid)[:3]}")

    source_guard = SourceGuard(
        output_dir=output_dir,
        cache_ids=set(plan["cache_records"]),
    )
    api_guard = ApiGuard()
    cache = ReportPdfTextCache(args.cache_dir)
    delay_rng = random.Random(args.seed + 3000)
    quality_skips_path = output_dir / "quality_skips.jsonl"
    permanent_skips = load_quality_skips(quality_skips_path)
    write_partial_sample(output_dir, plan["base_rows"], new_rows)
    progress_snapshot(
        output_dir=output_dir,
        base_records=[
            completed[row["report_id"]]
            for row in plan["base_rows"]
            if row["report_id"] in completed
        ],
        new_records=[
            completed[row["report_id"]]
            for row in new_rows
            if row["report_id"] in completed
        ],
        batches=batches,
        source_guard=source_guard,
        api_guard=api_guard,
        status="running",
    )

    for batch in batches:
        while True:
            expected_rows = plan["base_rows"] + [
                row for item in batches for row in item["rows"]
            ]
            result = label_batch(
                batch=batch,
                labels_path=labels_path,
                expected_rows=expected_rows,
                key=key,
                api_guard=api_guard,
            )
            if not result["failed_ids"]:
                break
            repair_batch(
                batch=batch,
                failed_ids=result["failed_ids"],
                batches=batches,
                plan=plan,
                labels_path=labels_path,
                cache=cache,
                source_guard=source_guard,
                delay_rng=delay_rng,
                quality_skips_path=quality_skips_path,
                permanent_skips=permanent_skips,
            )
            validate_batches(batches, plan)

    new_rows = [row for batch in batches for row in batch["rows"]]
    completed = labeling.load_checkpoint(labels_path, plan["base_rows"] + new_rows)
    write_partial_sample(output_dir, plan["base_rows"], new_rows)
    progress_snapshot(
        output_dir=output_dir,
        base_records=[completed[row["report_id"]] for row in plan["base_rows"]],
        new_records=[completed[row["report_id"]] for row in new_rows],
        batches=batches,
        source_guard=source_guard,
        api_guard=api_guard,
        status="running",
    )
    attempted_ids = {
        report_id for batch in batches for report_id in batch["attempted_ids"]
    }
    used_ids = set(plan["base_ids"]) | {row["report_id"] for row in new_rows}
    used_bodies = set(plan["base_bodies"]) | {
        labeling.normalized_excerpt(row["excerpt"]) for row in new_rows
    }

    try:
        while len(new_rows) < NEW_COUNT:
            phase, pool, need = choose_phase(
                plan=plan,
                attempted_ids=attempted_ids,
                new_rows=new_rows,
            )
            if need <= 0:
                raise ValueError(f"{phase} 的剩余配额计算异常")
            rows, attempted, metrics = build_batch(
                pool=pool,
                phase=phase,
                need=need,
                attempted_ids=attempted_ids,
                used_ids=used_ids,
                used_bodies=used_bodies,
                cache=cache,
                source_guard=source_guard,
                delay_rng=delay_rng,
                quality_skips_path=quality_skips_path,
                permanent_skips=permanent_skips,
            )
            if not rows:
                raise ValueError(f"{phase} 候选池已耗尽，仍缺 {need} 篇")
            batch = {
                "batch": len(batches) + 1,
                "phase": phase,
                "created_at": utc_now(),
                "requested_qualified": need,
                "attempted_count": len(attempted),
                "attempted_ids": attempted,
                "rows": rows,
                "source_metrics": metrics,
            }
            save_batch(output_dir, batch)
            batches.append(batch)
            validate_batches(batches, plan)
            new_rows.extend(rows)
            expected_rows = plan["base_rows"] + new_rows
            labels_path = output_dir / "labels.jsonl"
            completed = labeling.load_checkpoint(labels_path, expected_rows)
            while True:
                result = label_batch(
                    batch=batch,
                    labels_path=labels_path,
                    expected_rows=expected_rows,
                    key=key,
                    api_guard=api_guard,
                )
                if not result["failed_ids"]:
                    break
                replacements = repair_batch(
                    batch=batch,
                    failed_ids=result["failed_ids"],
                    batches=batches,
                    plan=plan,
                    labels_path=labels_path,
                    cache=cache,
                    source_guard=source_guard,
                    delay_rng=delay_rng,
                    quality_skips_path=quality_skips_path,
                    permanent_skips=permanent_skips,
                )
                new_rows = [row for item in batches for row in item["rows"]]
                expected_rows = plan["base_rows"] + new_rows
                if replacements:
                    print(
                        f"批次 {batch['batch']} 替换后重试标注",
                        flush=True,
                    )
            new_rows = [row for item in batches for row in item["rows"]]
            used_ids = set(plan["base_ids"]) | {row["report_id"] for row in new_rows}
            used_bodies = set(plan["base_bodies"]) | {
                labeling.normalized_excerpt(row["excerpt"]) for row in new_rows
            }
            completed = labeling.load_checkpoint(labels_path, expected_rows)
            write_partial_sample(output_dir, plan["base_rows"], new_rows)
            snapshot = progress_snapshot(
                output_dir=output_dir,
                base_records=[completed[row["report_id"]] for row in plan["base_rows"]],
                new_records=[completed[row["report_id"]] for row in new_rows],
                batches=batches,
                source_guard=source_guard,
                api_guard=api_guard,
                status="running",
            )
            print(
                f"批次 {len(batches)} 完成：新增 {snapshot['new_completed']}/"
                f"{NEW_COUNT}，最终 {snapshot['final_completed']}/{FINAL_COUNT}",
                flush=True,
            )
    except (SourceBlocked, ApiBlocked, FatalLabelError) as exc:
        partial = progress_snapshot(
            output_dir=output_dir,
            base_records=[
                completed[row["report_id"]]
                for row in plan["base_rows"]
                if row["report_id"] in completed
            ],
            new_records=[
                completed[row["report_id"]]
                for row in new_rows
                if row["report_id"] in completed
            ],
            batches=batches,
            source_guard=source_guard,
            api_guard=api_guard,
            status="blocked",
        )
        _write_text_atomic(
            output_dir / "run_blocked.json",
            json.dumps(
                {"created_at": utc_now(), "error": str(exc), "progress": partial},
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
        )
        print(f"任务已安全停止：{exc}", flush=True)
        return 75

    completed = labeling.load_checkpoint(labels_path, plan["base_rows"] + new_rows)
    finalize(
        output_dir=output_dir,
        base_rows=plan["base_rows"],
        new_rows=new_rows,
        completed=completed,
        batches=batches,
        plan=plan,
        source_guard=source_guard,
        api_guard=api_guard,
    )
    print(
        json.dumps(
            {
                "status": "complete",
                "total": FINAL_COUNT,
                "output_dir": str(output_dir),
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "reports" / "laya_finetune" / "full3000",
    )
    parser.add_argument("--reports-dir", type=Path, default=RAW_REPORTS_DIR)
    parser.add_argument("--cache-dir", type=Path, default=PDF_CACHE_DIR)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    args.output_dir = args.output_dir.resolve()
    load_dotenv(ROOT / "llm/.env")
    key = os.environ.get("SILICONFLOW_API_KEY", "").strip()
    if not key:
        parser.error("SILICONFLOW_API_KEY is required")
    with FileLock(args.output_dir / ".run.lock", timeout=0):
        return run(args, key)


if __name__ == "__main__":
    raise SystemExit(main())
