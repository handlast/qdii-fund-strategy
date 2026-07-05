"""Unified daily data fetch pipeline.

This module orchestrates the existing fetch and factor scripts. It keeps the
source-specific adapters in their current files, and standardizes execution,
step selection, run summaries, and factor-diff reporting.
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Callable

from core.config import DATA_DIR, ROOT

log = logging.getLogger(__name__)

FACTOR_DIR = DATA_DIR / "factor" / "daily"


@dataclass(frozen=True)
class DailyFetchConfig:
    profile: str = "daily"
    days: int = 1
    min_reports: int = 3
    market_start_date: str | None = None
    market_end_date: str | None = None
    stock_codes: tuple[str, ...] = ()
    skip_llm: bool = False
    skip_market: bool = False
    only_steps: tuple[str, ...] = ()
    skip_steps: tuple[str, ...] = ()
    fail_fast: bool = False
    run_dir: Path = field(default_factory=lambda: DATA_DIR / "fetch_runs")
    target_date: date = field(default_factory=date.today)


@dataclass(frozen=True)
class DailyFetchStep:
    step_id: str
    desc: str
    group: str
    timeout: int
    command_builder: Callable[[DailyFetchConfig], list[str]]

    def command(self, config: DailyFetchConfig) -> list[str]:
        return self.command_builder(config)


@dataclass
class DailyFetchStepResult:
    step_id: str
    desc: str
    command: list[str]
    ok: bool
    returncode: int | None
    elapsed_sec: float
    stdout_tail: list[str] = field(default_factory=list)
    stderr_tail: list[str] = field(default_factory=list)
    error: str = ""
    log_path: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "step_id": self.step_id,
            "desc": self.desc,
            "command": self.command,
            "ok": self.ok,
            "returncode": self.returncode,
            "elapsed_sec": round(self.elapsed_sec, 1),
            "stdout_tail": self.stdout_tail,
            "stderr_tail": self.stderr_tail,
            "error": self.error,
            "log_path": self.log_path,
        }


@dataclass
class DailyFetchRunResult:
    profile: str
    target_date: str
    elapsed_sec: float
    steps: list[DailyFetchStepResult]
    before_snapshot: dict[str, dict[str, object]]
    after_snapshot: dict[str, dict[str, object]]
    changes: list[str]
    summary_path: Path | None = None

    @property
    def ok_count(self) -> int:
        return sum(1 for step in self.steps if step.ok)

    @property
    def fail_count(self) -> int:
        return sum(1 for step in self.steps if not step.ok)

    @property
    def ok(self) -> bool:
        return self.fail_count == 0

    def to_dict(self) -> dict[str, object]:
        return {
            "profile": self.profile,
            "target_date": self.target_date,
            "elapsed_sec": round(self.elapsed_sec, 1),
            "ok_count": self.ok_count,
            "fail_count": self.fail_count,
            "steps": [step.to_dict() for step in self.steps],
            "changes": self.changes,
            "before_snapshot": self.before_snapshot,
            "after_snapshot": self.after_snapshot,
            "summary_path": str(self.summary_path) if self.summary_path else "",
        }


StepRunner = Callable[[DailyFetchStep, DailyFetchConfig], DailyFetchStepResult]


def _script(*parts: str) -> str:
    return str(ROOT.joinpath(*parts))


def _news_command(config: DailyFetchConfig) -> list[str]:
    return [sys.executable, _script("tools", "news_fetch.py"), "daily", *config.stock_codes]


def _news_llm_command(config: DailyFetchConfig) -> list[str]:
    return [sys.executable, _script("tools", "news_fetch.py"), "daily-llm", *config.stock_codes]


def _policy_command(config: DailyFetchConfig) -> list[str]:
    return [sys.executable, _script("tools", "policy_mine.py")]


def _report_fetch_command(config: DailyFetchConfig) -> list[str]:
    return [sys.executable, _script("scripts", "report_fetch.py"), "--days", str(config.days)]


def _report_mine_command(config: DailyFetchConfig) -> list[str]:
    return [sys.executable, _script("scripts", "report_mine.py")]


def _market_fetch_command(config: DailyFetchConfig) -> list[str]:
    command = [
        sys.executable,
        _script("scripts", "market_fetch.py"),
        "--days",
        str(config.days),
        "--min-reports",
        str(config.min_reports),
    ]
    if config.market_start_date:
        command.extend(["--start-date", config.market_start_date])
    if config.market_end_date:
        command.extend(["--end-date", config.market_end_date])
    return command


def _market_mine_command(config: DailyFetchConfig) -> list[str]:
    command = [
        sys.executable,
        _script("scripts", "market_mine.py"),
        "--days",
        str(config.days),
    ]
    if config.market_start_date:
        command.extend(["--start-date", config.market_start_date])
    if config.market_end_date:
        command.extend(["--end-date", config.market_end_date])
    return command


STEP_REGISTRY: dict[str, DailyFetchStep] = {
    "news": DailyFetchStep("news", "Fetch news and raw signals", "source", 120, _news_command),
    "news_llm": DailyFetchStep("news_llm", "Fetch news and run top-item LLM extraction", "llm", 240, _news_llm_command),
    "policy": DailyFetchStep("policy", "Mine policy factors with LLM", "llm", 120, _policy_command),
    "report_fetch": DailyFetchStep("report_fetch", "Fetch report raw data and basic report factors", "report", 180, _report_fetch_command),
    "report_mine": DailyFetchStep("report_mine", "Mine report momentum and density factors", "report", 120, _report_mine_command),
    "market_fetch": DailyFetchStep("market_fetch", "Fetch market index and stock data", "market", 300, _market_fetch_command),
    "market_mine": DailyFetchStep("market_mine", "Mine market factors", "market", 120, _market_mine_command),
}

PROFILE_STEPS: dict[str, tuple[str, ...]] = {
    "daily": ("news", "policy", "report_fetch", "report_mine", "market_fetch", "market_mine"),
    "midday": ("news", "policy", "report_fetch", "report_mine", "market_fetch", "market_mine"),
    "signals": (),
    "market": ("market_fetch", "market_mine"),
}


def available_step_ids() -> tuple[str, ...]:
    return tuple(STEP_REGISTRY)


def resolve_steps(config: DailyFetchConfig) -> list[DailyFetchStep]:
    if config.profile not in PROFILE_STEPS:
        raise ValueError(f"unknown daily fetch profile: {config.profile}")

    ids = list(config.only_steps or PROFILE_STEPS[config.profile])
    unknown = [step_id for step_id in ids if step_id not in STEP_REGISTRY]
    if unknown:
        raise ValueError(f"unknown daily fetch step(s): {', '.join(unknown)}")

    skip = set(config.skip_steps)
    unknown_skip = [step_id for step_id in skip if step_id not in STEP_REGISTRY]
    if unknown_skip:
        raise ValueError(f"unknown skipped step(s): {', '.join(unknown_skip)}")

    steps = [STEP_REGISTRY[step_id] for step_id in ids if step_id not in skip]
    if config.skip_llm:
        steps = [step for step in steps if step.group != "llm"]
    if config.skip_market:
        steps = [step for step in steps if step.group != "market"]
    return steps


def _tail(text: str | None, limit: int = 8) -> list[str]:
    if not text:
        return []
    lines = [line for line in text.splitlines() if line.strip()]
    return lines[-limit:]


def _to_text(value: str | bytes | None) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _step_failure_error(step: DailyFetchStep, detail: str) -> str:
    return f"{step.step_id} {detail}; skip with --skip {step.step_id} or run selected steps with --only"


def _display_path(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def write_step_log(
    step: DailyFetchStep,
    config: DailyFetchConfig,
    command: list[str],
    elapsed_sec: float,
    returncode: int | None,
    stdout: str | bytes | None = "",
    stderr: str | bytes | None = "",
    error: str = "",
) -> str:
    """Persist full stdout/stderr for one daily-fetch step."""
    try:
        log_dir = config.run_dir / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%H%M%S_%f")
        path = log_dir / f"{config.target_date.isoformat()}_{config.profile}_{step.step_id}_{stamp}.log"
        content = [
            f"step_id: {step.step_id}",
            f"desc: {step.desc}",
            f"command: {json.dumps(command, ensure_ascii=False)}",
            f"returncode: {returncode}",
            f"elapsed_sec: {elapsed_sec:.1f}",
        ]
        if error:
            content.append(f"error: {error}")
        content.extend([
            "",
            "----- stdout -----",
            _to_text(stdout),
            "",
            "----- stderr -----",
            _to_text(stderr),
            "",
        ])
        path.write_text("\n".join(content), encoding="utf-8")
        return _display_path(path)
    except OSError as exc:
        log.warning("write step log failed for %s: %s", step.step_id, exc)
        return ""


def run_step_subprocess(step: DailyFetchStep, config: DailyFetchConfig) -> DailyFetchStepResult:
    command = step.command(config)
    start = time.monotonic()
    try:
        completed = subprocess.run(
            command,
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=step.timeout,
        )
        elapsed = time.monotonic() - start
        log_path = write_step_log(
            step,
            config,
            command,
            elapsed,
            completed.returncode,
            stdout=completed.stdout,
            stderr=completed.stderr,
        )
        error = "" if completed.returncode == 0 else _step_failure_error(step, f"exited with code {completed.returncode}")
        return DailyFetchStepResult(
            step_id=step.step_id,
            desc=step.desc,
            command=command,
            ok=completed.returncode == 0,
            returncode=completed.returncode,
            elapsed_sec=elapsed,
            stdout_tail=_tail(completed.stdout),
            stderr_tail=_tail(completed.stderr),
            error=error,
            log_path=log_path,
        )
    except subprocess.TimeoutExpired as exc:
        elapsed = time.monotonic() - start
        stdout = _to_text(exc.stdout)
        stderr = _to_text(exc.stderr)
        error = _step_failure_error(step, f"timeout after {step.timeout}s")
        log_path = write_step_log(
            step,
            config,
            command,
            elapsed,
            None,
            stdout=stdout,
            stderr=stderr,
            error=error,
        )
        return DailyFetchStepResult(
            step_id=step.step_id,
            desc=step.desc,
            command=command,
            ok=False,
            returncode=None,
            elapsed_sec=elapsed,
            stdout_tail=_tail(stdout),
            stderr_tail=_tail(stderr),
            error=error,
            log_path=log_path,
        )
    except Exception as exc:
        elapsed = time.monotonic() - start
        error = str(exc)
        log_path = write_step_log(
            step,
            config,
            command,
            elapsed,
            None,
            error=error,
        )
        return DailyFetchStepResult(
            step_id=step.step_id,
            desc=step.desc,
            command=command,
            ok=False,
            returncode=None,
            elapsed_sec=elapsed,
            error=error,
            log_path=log_path,
        )


def load_factor_snapshot(target_date: date | str | None = None) -> dict[str, dict[str, object]]:
    if target_date is None:
        ds = date.today().isoformat()
    elif isinstance(target_date, date):
        ds = target_date.isoformat()
    else:
        ds = target_date

    snapshot: dict[str, dict[str, object]] = {}
    files = {
        "policy": FACTOR_DIR / f"{ds}.json",
        "report_heat": FACTOR_DIR / "report_heat" / f"{ds}.json",
        "sector_density": FACTOR_DIR / "sector_density" / f"{ds}.json",
        "report_momentum": FACTOR_DIR / "report_momentum" / f"{ds}.json",
        "market": FACTOR_DIR / "market" / f"{ds}.json",
    }
    for name, path in files.items():
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            log.warning("skip factor snapshot %s: %s", path, exc)
            continue
        snapshot[name] = {
            key: val
            for key, val in data.items()
            if key != "date" and isinstance(val, (int, float))
        }
    return snapshot


def diff_snapshot(
    before: dict[str, dict[str, object]],
    after: dict[str, dict[str, object]],
) -> list[str]:
    changes: list[str] = []
    for source, new_values in after.items():
        old_values = before.get(source, {})
        for key, value in new_values.items():
            old = old_values.get(key)
            if old is None:
                changes.append(f"{source}.{key}: added = {value}")
            elif isinstance(value, (int, float)) and isinstance(old, (int, float)):
                if abs(float(value) - float(old)) > 1e-9:
                    changes.append(f"{source}.{key}: {old} -> {value}")
    return changes


def write_run_summary(result: DailyFetchRunResult, run_dir: Path) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%H%M%S")
    path = run_dir / f"{result.target_date}_{result.profile}_{stamp}.json"
    path.write_text(json.dumps(result.to_dict(), ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return path


def run_daily_fetch(
    config: DailyFetchConfig,
    runner: StepRunner | None = None,
) -> DailyFetchRunResult:
    steps = resolve_steps(config)
    run_one = runner or run_step_subprocess
    before = load_factor_snapshot(config.target_date)

    start = time.monotonic()
    results: list[DailyFetchStepResult] = []
    log.info("daily fetch profile=%s date=%s steps=%d", config.profile, config.target_date.isoformat(), len(steps))

    for index, step in enumerate(steps, start=1):
        log.info("step %d/%d %s: %s", index, len(steps), step.step_id, step.desc)
        result = run_one(step, config)
        results.append(result)
        status = "ok" if result.ok else "failed"
        log.info("  %s in %.1fs", status, result.elapsed_sec)
        for line in result.stdout_tail[-3:]:
            log.info("  %s", line[:160])
        for line in result.stderr_tail[-3:]:
            log.warning("  %s", line[:160])
        if result.error:
            log.warning("  %s", result.error)
        if result.log_path:
            log.info("  full log: %s", result.log_path)
        if not result.ok and config.fail_fast:
            break

    after = load_factor_snapshot(config.target_date)
    elapsed = time.monotonic() - start
    run_result = DailyFetchRunResult(
        profile=config.profile,
        target_date=config.target_date.isoformat(),
        elapsed_sec=elapsed,
        steps=results,
        before_snapshot=before,
        after_snapshot=after,
        changes=diff_snapshot(before, after),
    )
    run_result.summary_path = write_run_summary(run_result, config.run_dir)
    return run_result
