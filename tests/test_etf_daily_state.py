from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import build_etf_daily_state as state
from scripts import report_signal_daily, research_laya


def registry() -> dict:
    return {
        "etfs": [
            {
                "etf_code": "512480",
                "etf_name": "半导体ETF",
                "sw_names": ["半导体"],
                "em_names": ["半导体"],
                "policy_keywords": ["半导体"],
            }
        ]
    }


def prediction(
    report_id: str, day: str, trend: str, evidence: float, risk: float
) -> dict:
    return {
        "report_id": report_id,
        "published_at": day,
        "sw_name": "半导体",
        "predicted": {
            "trend_direction": trend,
            "evidence_raw_score": evidence,
            "risk_true_probability": risk,
        },
    }


def test_actual_registry_is_unique_and_has_exact_27_price_codes() -> None:
    actual = json.loads(state.REGISTRY.read_text(encoding="utf-8"))
    state.validate_registry(actual)
    _, names = state.market_calendar(state.PRICES)
    assert {e["etf_code"] for e in actual["etfs"]} == set(names)


def test_registry_rejects_duplicate_code_and_conflicting_alias() -> None:
    entry = registry()["etfs"][0]
    with pytest.raises(ValueError, match="duplicate ETF"):
        state.validate_registry({"etfs": [entry, dict(entry)]}, expected_count=2)
    conflict = {**entry, "etf_code": "512481"}
    with pytest.raises(ValueError, match="conflicting"):
        state.validate_registry({"etfs": [entry, conflict]}, expected_count=2)


def test_rolling_window_excludes_t_plus_one_and_t_minus_14(tmp_path: Path) -> None:
    claims = tmp_path / "claims.jsonl"
    claims.write_text(
        "\n".join(
            json.dumps(row, ensure_ascii=False)
            for row in [
                {
                    "published_at": "2025-01-01",
                    "claims": [
                        {
                            "claim_id": "old",
                            "target_raw": "半导体",
                            "status": "observed",
                            "strength_score": 10,
                        }
                    ],
                },
                {
                    "published_at": "2025-01-02",
                    "claims": [
                        {
                            "claim_id": "first",
                            "target_raw": "半导体",
                            "status": "observed",
                            "strength_score": 4,
                        }
                    ],
                },
                {
                    "published_at": "2025-01-16",
                    "claims": [
                        {
                            "claim_id": "future",
                            "target_raw": "半导体",
                            "status": "observed",
                            "strength_score": 9,
                        }
                    ],
                },
                {
                    "published_at": "2025-01-15",
                    "claims": [
                        {
                            "claim_id": "rejected",
                            "target_raw": "半导体",
                            "status": "rejected",
                            "strength_score": 9,
                        }
                    ],
                },
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    reports, policies, coverage = state.collect_events(
        registry(),
        [
            prediction("old", "2025-01-01", "恶化", 1, 0.9),
            prediction("first", "2025-01-02", "改善", 4, 0.05),
            prediction("current", "2025-01-15", "恶化", 2, 0.02),
            prediction("future", "2025-01-16", "恶化", 1, 0.99),
        ],
        [claims],
    )
    rows = list(
        state.daily_rows(
            registry(), [date(2025, 1, 15), date(2025, 1, 16)], reports, policies
        )
    )
    t, next_day = rows
    assert t["laya_report_count_14d"] == 2
    assert t["laya_evidence_mean_14d"] == 3
    assert t["laya_trend_net_14d"] == 0
    assert t["laya_risk_prob_max_14d"] == 0.05
    assert t["laya_risk_flag_005_14d"] is True
    assert (t["policy_claim_count_14d"], t["policy_strength_14d"]) == (1, 4)
    assert next_day["laya_risk_prob_max_14d"] == 0.99
    assert next_day["policy_strength_14d"] == 9
    assert coverage["policy"]["total_claims"] == 4
    assert coverage["policy"]["eligible_claims"] == 3


def test_empty_or_missing_policy_degrades_gracefully(tmp_path: Path) -> None:
    reports, policies, coverage = state.collect_events(
        registry(), [], [tmp_path / "missing.jsonl"]
    )
    row = next(
        iter(state.daily_rows(registry(), [date(2025, 1, 15)], reports, policies))
    )
    assert coverage["policy"]["total_claims"] == 0
    assert len(coverage["policy"]["missing_files"]) == 1
    assert (
        row["policy_ignited_14d"],
        row["policy_strength_14d"],
        row["policy_claim_count_14d"],
    ) == (False, 0.0, 0)
    assert row["laya_evidence_mean_14d"] is None
    assert row["laya_trend_net_14d"] is None
    assert row["laya_risk_prob_max_14d"] is None
    assert row["laya_risk_flag_005_14d"] is False


def test_policy_longest_overlapping_alias_and_separate_targets() -> None:
    keywords = {"电子": "111111", "消费电子": "222222", "半导体": "333333"}
    assert state.policy_matches("支持消费电子和半导体", keywords) == {
        "222222",
        "333333",
    }


def test_flat_policy_claim_is_eligible(tmp_path: Path) -> None:
    path = tmp_path / "claim.jsonl"
    path.write_text(
        json.dumps(
            {
                "claim_id": "flat",
                "published_at": "2025-01-15",
                "target_raw": "半导体",
                "status": "observed",
                "strength_score": 7,
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    reports, policies, coverage = state.collect_events(registry(), [], [path])
    row = next(
        iter(state.daily_rows(registry(), [date(2025, 1, 15)], reports, policies))
    )
    assert coverage["policy"]["eligible_matched_claims"] == 1
    assert row["policy_claim_count_14d"] == 1
    assert row["policy_strength_14d"] == 7


def test_checkpoint_argument_parsing_and_default() -> None:
    required = [
        "--as-of",
        "2025-01-15",
        "--sw-level",
        "l2",
        "--sw-code",
        "801080",
        "--sw-name",
        "半导体",
        "--sw-parent",
        "电子",
        "--report-industry",
        "半导体",
        "--etf-code",
        "512480",
        "--policy",
        "policy.json",
        "--policy-published-at",
        "2025-01-01",
    ]
    assert report_signal_daily.parse_args(required).checkpoint is None
    path = "reports/laya_finetune/runtime/checkpoints/full3000-unfreeze-v2/epoch-03"
    assert report_signal_daily.parse_args(
        [*required, "--checkpoint", path]
    ).checkpoint == Path(path)


def test_checkpoint_hash_reaches_subprocess_and_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "input.json"
    source.write_text(
        json.dumps(
            {"items": [{"report_id": "r1", "title": "标题", "excerpt": "摘要"}]},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    digest = hashlib.sha256(b"checkpoint").hexdigest()
    captured = {}

    def fake_run(*args, **kwargs):
        captured.update(json.loads(kwargs["input"]))
        return SimpleNamespace(
            stdout=json.dumps(
                {
                    "predictions": [
                        {
                            "answers": {
                                "evidence_score": {"score": 2.0},
                                "trend_direction": {"choice": "持平"},
                                "hit_policy_signal": {"choice": "false"},
                                "risk_alert": {"choice": "false"},
                            },
                            "usage": {"truncated": False},
                        }
                    ],
                    "laya_version": "test",
                    "torch_version": "test",
                }
            )
        )

    monkeypatch.setattr(research_laya.subprocess, "run", fake_run)
    args = SimpleNamespace(
        input=source,
        raw_root=tmp_path,
        mode="report-audit",
        limit=None,
        target_industry=None,
        start=None,
        end=None,
    )
    report = research_laya.run(
        args, Path("python"), tmp_path / "checkpoint", weights_sha256=digest
    )
    assert captured["weights_sha256"] == digest
    assert captured["model_dir"] == str(tmp_path / "checkpoint")
    assert report["weights_sha256"] == digest
    assert report["model_revision"] == str(tmp_path / "checkpoint")


def test_daily_audit_passes_selected_checkpoint_to_laya(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    selected = tmp_path / "checkpoint"
    digest = hashlib.sha256(b"weights").hexdigest()
    seen = {}

    class FakeCache:
        def __init__(self, *_args, **_kwargs):
            pass

        def get(self, *_args):
            return {"excerpt": "摘要"}, None

    def fake_run(args, interpreter, model_dir, *, weights_sha256):
        seen.update(model_dir=model_dir, weights_sha256=weights_sha256)
        return {
            "weights_sha256": weights_sha256,
            "rows": [{"id": "r1", "model_truncated": False}],
        }

    monkeypatch.setattr(report_signal_daily, "ReportPdfTextCache", FakeCache)
    monkeypatch.setattr(
        report_signal_daily,
        "_laya_runtime",
        lambda checkpoint: (Path("python"), checkpoint),
    )
    monkeypatch.setattr(research_laya, "run", fake_run)
    metadata = {}
    rows, failures, complete = report_signal_daily._audit_reports(
        [{"infoCode": "r1", "title": "标题", "publishDate": "2025-01-15"}],
        sw_industry={"sw_name": "半导体"},
        raw_industry="半导体",
        policy_signals=[],
        cache_dir=tmp_path,
        timeout_seconds=1,
        checkpoint=selected,
        weights_sha256=digest,
        model_metadata=metadata,
    )
    assert complete and not failures and rows[0]["id"] == "r1"
    assert seen == {"model_dir": selected, "weights_sha256": digest}
    assert metadata["weights_sha256"] == digest and metadata["inference_ran"] is True
