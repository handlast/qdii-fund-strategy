from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import research_laya


def test_industry_input_rows_keeps_only_reports() -> None:
    body = json.dumps(
        {
            "items": [
                {
                    "infoCode": "report-1",
                    "title": "行业周报：需求改善",
                    "qtype": 1,
                    "publishDate": "2025-03-31",
                    "industryName": "农业",
                },
                {"infoCode": "other-1", "title": "非研报", "qtype": 2},
            ]
        }
    )

    assert list(research_laya.input_rows("industry", body, Path("."))) == [
        (
            "report-1",
            "行业周报：需求改善",
            {"published_at": "2025-03-31", "industry": "农业"},
        )
    ]


def test_t_signal_input_rows_preserves_fund_code_for_multi_fund_bridge() -> None:
    body = (
        "date,fund_code,baseline_ready,signal_status,action,trend_score\n"
        "2026-07-01,000001,true,ready,buy,2\n"
    )

    rows = list(research_laya.input_rows("t-signals", body, Path(".")))

    assert rows == [
        (
            "000001:2026-07-01",
            '{"trend_score": 2}',
            {
                "baseline_action": "buy",
                "date": "2026-07-01",
                "fund_code": "000001",
            },
        )
    ]


def test_t_signal_run_applies_inclusive_date_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "signals.csv"
    path.write_text(
        (
            "date,fund_code,baseline_ready,signal_status,action,trend_score\n"
            "2025-01-01,000001,true,ready,buy,2\n"
            "2025-02-01,000001,true,ready,sell,-2\n"
        ),
        encoding="utf-8",
    )
    captured: dict = {}

    def fake_subprocess(command, *, input, **kwargs):
        captured["request"] = json.loads(input)
        return SimpleNamespace(
            stdout=json.dumps(
                {
                    "predictions": [
                        {
                            "answers": {
                                "action": {
                                    "type": "choice",
                                    "choice": "buy",
                                    "probabilities": {
                                        "buy": 0.40,
                                        "sell": 0.30,
                                        "hold": 0.30,
                                    },
                                }
                            },
                            "usage": {"truncated": False},
                        }
                    ],
                    "laya_version": "0.5.5",
                    "torch_version": "2.15.0+cpu",
                }
            )
        )

    monkeypatch.setattr(research_laya.subprocess, "run", fake_subprocess)
    args = SimpleNamespace(
        input=path,
        raw_root=tmp_path,
        mode="t-signals",
        limit=None,
        target_industry=None,
        start="2025-01-01",
        end="2025-01-31",
    )

    report = research_laya.run(args, Path("python"), Path("model"))

    assert len(captured["request"]["texts"]) == 1
    assert report["count"] == 1
    assert report["rows"][0]["id"] == "000001:2025-01-01"
    assert report["rows"][0]["date"] == "2025-01-01"
    assert report["rows"][0]["fund_code"] == "000001"
    assert report["rows"][0]["filtered_action"] == "buy"


def test_policy_input_rows_rejects_snapshot_hash_mismatch(tmp_path: Path) -> None:
    raw_root = tmp_path / "raw"
    raw_root.mkdir()
    snapshot = raw_root / "policy.htm"
    snapshot.write_text(
        "<html><body><article>政策正文</article></body></html>", encoding="utf-8"
    )
    row = {
        "candidate_id": "policy-1",
        "title": "政策标题",
        "snapshot_raw_path": "policy.htm",
        "snapshot_content_hash": "0" * 64,
    }

    with pytest.raises(ValueError, match="policy snapshot hash mismatch"):
        next(research_laya.input_rows("policy", json.dumps(row), raw_root))


def test_industry_run_keeps_research_gate_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "industry.json"
    path.write_text(
        json.dumps(
            {
                "items": [
                    {
                        "infoCode": "report-1",
                        "title": "行业周报：需求改善",
                        "qtype": 1,
                        "publishDate": "2025-03-31",
                        "industryName": "农业",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    captured: dict = {}

    def fake_subprocess(command, *, input, **kwargs):
        captured["command"] = command
        captured["request"] = json.loads(input)
        return SimpleNamespace(
            stdout=json.dumps(
                {
                    "predictions": [
                        {
                            "answers": {
                                "direction": {
                                    "type": "choice",
                                    "choice": "positive",
                                    "probabilities": {
                                        "positive": 0.8,
                                        "negative": 0.1,
                                        "unclear": 0.1,
                                    },
                                    "answer_confidence": 0.8,
                                },
                                "direction_score": {
                                    "type": "score",
                                    "score": 3.1,
                                    "probabilities": {
                                        "0": 0.0,
                                        "1": 0.1,
                                        "2": 0.2,
                                        "3": 0.3,
                                        "4": 0.4,
                                    },
                                    "answer_confidence": 0.4,
                                },
                            },
                            "usage": {"truncated": False},
                        }
                    ],
                    "laya_version": "0.5.5",
                    "torch_version": "2.15.0+cpu",
                }
            )
        )

    monkeypatch.setattr(research_laya.subprocess, "run", fake_subprocess)
    args = SimpleNamespace(
        input=path,
        raw_root=tmp_path,
        mode="industry",
        limit=None,
        target_industry=None,
    )

    report = research_laya.run(args, Path("python"), Path("model"))

    assert report["input_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert report["count"] == 1
    assert report["rows"][0]["id"] == "report-1"
    assert report["rows"][0]["answers"]["direction"]["choice"] == "positive"
    assert report["rows"][0]["signed_score"] == 0.7
    assert report["rows"][0]["direction_uncertainty"] == 0.2
    assert report["rows"][0]["native_score"] == 3.1
    assert report["score_method"] == ("positive_probability_minus_negative_probability")
    assert report["native_score_method"] == "expected_ordinal_level_0_4"
    assert report["research_only"] is True
    assert report["production_allowed"] is False
    assert report["gate_unlock"] is False
    assert captured["request"]["questions"] == research_laya.QUESTIONS["industry"]
