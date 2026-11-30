import json

import pytest

from core.report_pdf_cache import ReportPdfCacheError
from scripts import run_laya_full3000 as runner


def test_pdf_failure_streak_cools_down_three_times_then_stops(tmp_path):
    sleeps = []
    guard = runner.SourceGuard(
        output_dir=tmp_path,
        cache_ids=set(),
        sleep=sleeps.append,
        logger=lambda _message: None,
    )
    row = {
        "report_id": "r1",
        "sampling_group": "strong_negative",
    }

    for _ in range(15):
        guard.failure(row, "HTTP 403")
    assert sleeps == [600, 600, 600]
    assert guard.cooldowns == 3

    for _ in range(4):
        guard.failure(row, "HTTP 429")
    with pytest.raises(runner.SourceBlocked):
        guard.failure(row, "empty response")
    assert (tmp_path / "source_blocked.json").is_file()
    assert len((tmp_path / "download_failures.jsonl").read_text().splitlines()) == 20


def test_api_cooldown_after_eleven_consecutive_outages(monkeypatch):
    sleeps = []
    guard = runner.ApiGuard(sleep=sleeps.append)
    for _ in range(10):
        assert not guard.event("HTTP 503")
    assert guard.event("ReadTimeout")
    guard.cool_down()
    assert sleeps == [300]
    assert not guard.paused
    assert not guard.event("HTTP 200")


def test_pdf_parse_failure_is_quality_skip_not_source_failure(tmp_path):
    class FailingCache:
        def get(self, _report_id):
            raise ReportPdfCacheError("first page has no extractable body paragraph")

    guard = runner.SourceGuard(
        output_dir=tmp_path,
        cache_ids=set(),
        sleep=lambda _seconds: None,
        logger=lambda _message: None,
    )
    result, failure = runner.materialize(
        FailingCache(),
        {
            "report_id": "r1",
            "sampling_group": "strong_negative",
        },
        guard,
        delay_rng=type(
            "Rng",
            (),
            {"uniform": staticmethod(lambda *_args: 0)},
        )(),
    )
    assert result is None
    assert runner.is_quality_failure(failure)
    assert guard.failures == 0
    assert not (tmp_path / "download_failures.jsonl").exists()


def test_distribution_and_batch_order_validation(tmp_path):
    records = [
        {
            "report_id": f"r{i}",
            "published_at": "2024-01-01",
            "sw_name": "电池",
            "label": {
                "evidence_score": 4,
                "trend_direction": "改善",
                "risk_alert": i == 0,
            },
        }
        for i in range(3)
    ]
    stats = runner.distribution(records)
    assert stats["count"] == 3
    assert stats["evidence_score"]["4"] == 3
    assert stats["trend_direction"]["改善"] == 3
    assert stats["risk_alert"] == {"true": 1, "false": 2}

    plan = {
        "base_ids": {"base"},
        "base_bodies": {"basebody"},
        "risk_rows": [{"report_id": "risk"}],
        "catalyst_rows": [{"report_id": "catalyst"}],
        "balanced_rows": [{"report_id": "balanced"}],
    }
    batches = [
        {
            "batch": 1,
            "phase": "strong_catalyst",
            "rows": [
                {
                    "report_id": "catalyst",
                    "excerpt": "催化正文" * 30,
                }
            ],
        },
        {
            "batch": 2,
            "phase": "strong_negative",
            "rows": [
                {
                    "report_id": "risk",
                    "excerpt": "利空正文" * 30,
                }
            ],
        },
    ]
    with pytest.raises(ValueError, match="优先级"):
        runner.validate_batches(batches, plan)


def test_balance_target_uses_actual_negative_acceptance():
    assert runner.balance_target(negative_accepted=442, catalyst_accepted=600) == 1008


def test_resume_batch_rows_are_merged_and_completed_phases_stay_frozen():
    plan = {
        "risk_rows": [{"report_id": "new-risk"}],
        "risk_ids": {"new-risk"},
        "catalyst_rows": [],
        "catalyst_ids": set(),
        "balanced_rows": [],
    }
    batches = [
        {
            "phase": "strong_negative",
            "rows": [{"report_id": "old-risk", "sampling_group": "strong_negative"}],
        },
        {
            "phase": "strong_catalyst",
            "rows": [
                {"report_id": "old-catalyst", "sampling_group": "strong_catalyst"}
            ],
        },
    ]

    runner.merge_batch_rows_into_plan(plan, batches)

    assert {row["report_id"] for row in plan["risk_rows"]} == {
        "new-risk",
        "old-risk",
    }
    assert {row["report_id"] for row in plan["catalyst_rows"]} == {"old-catalyst"}
    phase, _pool, _need = runner.choose_phase(
        plan=plan,
        attempted_ids={"old-risk"},
        new_rows=[{"sampling_group": "strong_catalyst"}],
    )
    assert phase == "strong_catalyst"


def test_build_batch_assigns_phase_when_balanced_candidate_is_skipped(tmp_path):
    class FailingCache:
        def get(self, _report_id):
            raise ReportPdfCacheError("first page has no extractable body paragraph")

    guard = runner.SourceGuard(
        output_dir=tmp_path,
        cache_ids=set(),
        sleep=lambda _seconds: None,
        logger=lambda _message: None,
    )
    rows, attempted, _metrics = runner.build_batch(
        pool=[{"report_id": "r1"}],
        phase="cross_year_balance",
        need=1,
        attempted_ids=set(),
        used_ids=set(),
        used_bodies=set(),
        cache=FailingCache(),
        source_guard=guard,
        delay_rng=type(
            "Rng",
            (),
            {"uniform": staticmethod(lambda *_args: 0)},
        )(),
        quality_skips_path=tmp_path / "quality_skips.jsonl",
        permanent_skips=set(),
    )

    assert rows == []
    assert attempted == ["r1"]
    skipped = json.loads((tmp_path / "quality_skips.jsonl").read_text())
    assert skipped["sampling_group"] == "cross_year_balance"


def test_run_telemetry_survives_resume_counter_resets(tmp_path):
    batches = tmp_path / "batch_manifests"
    batches.mkdir()
    manifests = [
        {
            "batch": 1,
            "source_metrics": {"cache_hits": 2, "downloads": 5, "failures": 1},
            "replacement_source_metrics": {
                "cache_hits": 2,
                "downloads": 6,
                "failures": 1,
            },
        },
        {
            "batch": 2,
            "source_metrics": {"cache_hits": 1, "downloads": 3, "failures": 0},
            "replacement_source_metrics": None,
        },
    ]
    for manifest in manifests:
        (batches / f"batch_{manifest['batch']:04d}.json").write_text(
            json.dumps(manifest), encoding="utf-8"
        )
    (tmp_path / "run.one.stdout.log").write_text(
        "API 连续 11 次 503/超时，进入第 1/6 轮 5 分钟冷却\n",
        encoding="utf-8",
    )
    (tmp_path / "run.two.stdout.log").write_text(
        "API 连续 11 次 503/超时，进入第 2/6 轮 5 分钟冷却\n",
        encoding="utf-8",
    )

    telemetry = runner.aggregate_run_telemetry(tmp_path)

    assert telemetry["download"]["cache_hits"] == 3
    assert telemetry["download"]["downloads"] == 9
    assert telemetry["download"]["failures"] == 1
    assert telemetry["api"]["cooldowns"] == 2
    assert telemetry["api"]["max_round_observed"] == 2
