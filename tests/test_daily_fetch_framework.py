from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.daily_fetch import (
    DailyFetchConfig,
    STEP_REGISTRY,
    DailyFetchStep,
    DailyFetchStepResult,
    diff_snapshot,
    resolve_steps,
    run_daily_fetch,
    run_step_subprocess,
)


def test_resolve_midday_skip_flags() -> None:
    config = DailyFetchConfig(profile="midday", skip_llm=True, skip_market=True)
    assert [step.step_id for step in resolve_steps(config)] == ["news", "report_fetch", "report_mine"]


def test_resolve_only_steps_preserves_order() -> None:
    config = DailyFetchConfig(profile="daily", only_steps=("market_mine", "news"))
    assert [step.step_id for step in resolve_steps(config)] == ["market_mine", "news"]


def test_resolve_signals_defaults_to_no_external_fetch_steps() -> None:
    config = DailyFetchConfig(profile="signals")
    assert resolve_steps(config) == []


def test_resolve_signals_only_steps_can_run_external_fetch_steps() -> None:
    config = DailyFetchConfig(profile="signals", only_steps=("news", "report_fetch"))
    assert [step.step_id for step in resolve_steps(config)] == ["news", "report_fetch"]


def test_daily_step_registry_keeps_daily_signal_steps() -> None:
    assert set(STEP_REGISTRY) >= {
        "news",
        "policy",
        "report_fetch",
        "report_mine",
        "market_fetch",
        "market_mine",
    }


def test_market_backfill_args_are_explicit_only() -> None:
    daily = DailyFetchConfig(profile="market", days=1)
    daily_cmds = {step.step_id: step.command(daily) for step in resolve_steps(daily)}
    assert "--start-date" not in daily_cmds["market_fetch"]
    assert "--start-date" not in daily_cmds["market_mine"]

    backfill = DailyFetchConfig(
        profile="market",
        days=1,
        market_start_date="2021-01-01",
        market_end_date="2026-07-04",
    )
    backfill_cmds = {step.step_id: step.command(backfill) for step in resolve_steps(backfill)}
    assert backfill_cmds["market_fetch"][-4:] == ["--start-date", "2021-01-01", "--end-date", "2026-07-04"]
    assert backfill_cmds["market_mine"][-4:] == ["--start-date", "2021-01-01", "--end-date", "2026-07-04"]


def test_diff_snapshot_reports_added_and_changed_values() -> None:
    before = {"policy": {"score": 1.0, "count": 2}}
    after = {"policy": {"score": 1.5, "count": 2, "fresh": 1}}
    assert diff_snapshot(before, after) == [
        "policy.score: 1.0 -> 1.5",
        "policy.fresh: added = 1",
    ]


def test_run_daily_fetch_uses_injected_runner(tmp_path: Path) -> None:
    calls: list[str] = []

    def runner(step: DailyFetchStep, config: DailyFetchConfig) -> DailyFetchStepResult:
        calls.append(step.step_id)
        return DailyFetchStepResult(
            step_id=step.step_id,
            desc=step.desc,
            command=step.command(config),
            ok=True,
            returncode=0,
            elapsed_sec=0.01,
            stdout_tail=[f"{step.step_id} ok"],
        )

    result = run_daily_fetch(
        DailyFetchConfig(
            profile="daily",
            only_steps=("news", "report_mine"),
            run_dir=tmp_path,
            target_date=date(2026, 7, 4),
        ),
        runner=runner,
    )

    assert calls == ["news", "report_mine"]
    assert result.ok
    assert result.summary_path is not None
    assert result.summary_path.exists()


def test_run_daily_fetch_records_step_failure_boundary(tmp_path: Path) -> None:
    def runner(step: DailyFetchStep, config: DailyFetchConfig) -> DailyFetchStepResult:
        return DailyFetchStepResult(
            step_id=step.step_id,
            desc=step.desc,
            command=step.command(config),
            ok=False,
            returncode=7,
            elapsed_sec=0.01,
            stderr_tail=["simulated failure"],
            error=f"{step.step_id} exited with code 7; skip with --skip {step.step_id} or run selected steps with --only",
        )

    result = run_daily_fetch(
        DailyFetchConfig(
            profile="daily",
            only_steps=("news",),
            run_dir=tmp_path,
            target_date=date(2026, 7, 4),
        ),
        runner=runner,
    )

    assert not result.ok
    assert result.steps[0].step_id == "news"
    assert result.steps[0].error == "news exited with code 7; skip with --skip news or run selected steps with --only"


def test_run_step_subprocess_writes_full_log(tmp_path: Path) -> None:
    step = DailyFetchStep(
        "probe",
        "Probe step logging",
        "test",
        10,
        lambda _config: [
            sys.executable,
            "-c",
            "import sys; print('hello stdout'); print('hello stderr', file=sys.stderr)",
        ],
    )

    result = run_step_subprocess(
        step,
        DailyFetchConfig(run_dir=tmp_path, target_date=date(2026, 7, 4)),
    )

    assert result.ok
    assert result.log_path
    log_path = Path(result.log_path)
    assert log_path.exists()
    text = log_path.read_text(encoding="utf-8")
    assert "hello stdout" in text
    assert "hello stderr" in text


def test_run_step_subprocess_reports_timeout_boundary(tmp_path: Path) -> None:
    step = DailyFetchStep(
        "probe_timeout",
        "Probe timeout",
        "test",
        0.01,
        lambda _config: [sys.executable, "-c", "import time; time.sleep(1)"],
    )

    result = run_step_subprocess(
        step,
        DailyFetchConfig(run_dir=tmp_path, target_date=date(2026, 7, 4)),
    )

    assert not result.ok
    assert result.returncode is None
    assert result.error == "probe_timeout timeout after 0.01s; skip with --skip probe_timeout or run selected steps with --only"
