import json
from collections import Counter
from types import SimpleNamespace

import pytest

from scripts import label_laya_reports as labeling


def test_resume_keeps_valid_labels_and_retries_transient_failure(tmp_path, monkeypatch):
    rows = [
        {
            "report_id": str(i),
            "sw_name": name,
            "sw_code": code,
            "excerpt": str(i) + "新增订单增长30%。研报正文" * 30,
        }
        for i, (name, code) in enumerate(labeling.INDUSTRIES.items())
    ]
    args = SimpleNamespace(
        count=len(rows),
        seed=42,
        workers=1,
        output_dir=tmp_path,
        reports_dir=tmp_path,
        cache_dir=tmp_path,
        sample_from=None,
    )
    monkeypatch.setattr(labeling, "sample_reports", lambda *args: rows)
    delays = []
    monkeypatch.setattr(labeling.time, "sleep", delays.append)
    calls = []
    fail = {"1"}
    label = dict(
        reason="订单增长30%；无实质利空",
        evidence_score=4,
        trend_direction="改善",
        risk_alert=False,
    )

    def post(_url, **kwargs):
        payload = kwargs["json"]
        assert payload["temperature"] == 0
        assert payload["model"] == labeling.TEACHER
        assert payload["response_format"] == {"type": "json_object"}
        report_id = payload["messages"][-1]["content"][0]
        calls.append(report_id)
        if report_id in fail:
            return SimpleNamespace(status_code=429, headers={"Retry-After": "3"})
        return SimpleNamespace(
            status_code=200,
            json=lambda: {
                "choices": [
                    {"finish_reason": "stop", "message": {"content": json.dumps(label)}}
                ]
            },
        )

    monkeypatch.setattr(labeling.requests, "post", post)
    assert labeling.run(args, "test") == 1
    assert calls == ["0", "1", "1", "2", "3", "4"]
    assert delays == [3]
    checkpoint = tmp_path / "labels.jsonl"
    with checkpoint.open("ab") as handle:
        handle.write(b'{"report_id":')
    fail.clear()
    calls.clear()
    assert labeling.run(args, "test") == 0
    assert calls == ["1"]
    records = [
        json.loads(line) for line in checkpoint.read_text(encoding="utf-8").splitlines()
    ]
    assert {row["report_id"] for row in records} == {row["report_id"] for row in rows}
    assert len(records) == len(rows)
    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert summary["evidence_score"]["4"] == 5
    assert summary["trend_direction"]["改善"] == 5
    assert summary["risk_rate"] == 0
    assert len(summary["typical"]) == 5


def test_label_requires_two_reasons_and_source_number():
    label = dict(
        reason="仅定性指引；无实质利空",
        evidence_score=4,
        trend_direction="持平",
        risk_alert=False,
    )
    with pytest.raises(ValueError, match="正文数字"):
        labeling.validate_label(label, "上修指引")
    for evidence in ("GPT-5发布", "交付目标30万辆"):
        label["reason"] = f"{evidence}；无实质利空"
        with pytest.raises(ValueError, match="已实现"):
            labeling.validate_label(label, evidence)
    label["reason"] = "销量增35%；无实质利空"
    assert labeling.validate_label(label, "销量增35%") == label
    label["risk_alert"] = True
    with pytest.raises(ValueError, match="具体事件"):
        labeling.validate_label(label, "销量增35%")


def test_full_sample_has_balanced_and_distinct_keyword_cohorts(tmp_path, monkeypatch):
    raw = [
        dict(infoCode=f"{code}-{i}", title="销量承压", qtype=1, industryName=name)
        for name, code in labeling.FULL_INDUSTRIES.items()
        for i in range(85)
    ]
    (tmp_path / "2026-01-01.json").write_text(
        json.dumps({"items": raw + raw[:10]}), encoding="utf-8"
    )

    def cache_get(_self, report_id):
        return dict(excerpt=report_id + "研报正文。" * 25, source_url=report_id), True

    monkeypatch.setattr(labeling.ReportPdfTextCache, "get", cache_get)
    rows = labeling.sample_reports(800, 42, 8, tmp_path, tmp_path, [])
    assert len(rows) == len({row["report_id"] for row in rows}) == 800
    assert len({row["excerpt"] for row in rows}) == 800
    base = Counter(
        row["sw_code"] for row in rows if row["sampling_group"] == "balanced"
    )
    assert base == dict.fromkeys(labeling.FULL_INDUSTRIES.values(), 65)
    negative = [row for row in rows if row["sampling_group"] == "negative_keyword"]
    assert len(negative) == 150
    assert all(row["matched_keywords"] == ["承压"] for row in negative)

    attempts = []

    def unavailable(_url, **kwargs):
        assert kwargs["timeout"] == (8, 60)
        attempts.append(kwargs["json"]["messages"][-1]["content"])
        return SimpleNamespace(status_code=503, headers={})

    monkeypatch.setattr(labeling, "sample_reports", lambda *args: rows)
    monkeypatch.setattr(labeling.requests, "post", unavailable)
    delays = []
    monkeypatch.setattr(labeling.time, "sleep", delays.append)
    args = SimpleNamespace(
        count=800,
        negative_only=True,
        seed=42,
        workers=1,
        output_dir=tmp_path,
        reports_dir=tmp_path,
        cache_dir=tmp_path,
        sample_from=None,
    )
    assert labeling.run(args, "test") == 1
    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert len(summary["sample"]) == 800
    assert (
        summary["completed"] == 0
        and summary["failed"] == 3
        and summary["pending"] == 797
    )
    assert summary["paused_for_outage"] and summary["outage_streak"] == 11
    assert summary["cooldowns"] == 1
    assert (
        attempts
        == (
            [negative[0]["excerpt"]] * 4
            + [negative[1]["excerpt"]] * 4
            + [negative[2]["excerpt"]] * 3
        )
        * 2
    )
    round_delays = [5, 15, 30, 5, 15, 30, 5, 15]
    assert delays == round_delays + [60] + round_delays
    negative_summary = json.loads(
        (tmp_path / "negative_summary.json").read_text(encoding="utf-8")
    )
    assert negative_summary["requested"] == 150 and negative_summary["pending"] == 147

    (tmp_path / "cache.json").write_text(
        json.dumps(
            dict(
                report_id="extra",
                cache_version=labeling.CACHE_VERSION,
                excerpt="当期实际亏损",
            )
        ),
        encoding="utf-8",
    )
    options = {"电池": [{"report_id": "extra", "title": "电池行业周报"}]}
    assert (
        labeling.negative_candidates(options, set(), tmp_path, [])[0]["keyword_source"]
        == "excerpt"
    )
    assert labeling.negative_candidates(options, {"extra"}, tmp_path, []) == []


def test_strong_supplement_requires_keyword_and_excludes_normalized_duplicate(
    tmp_path, monkeypatch
):
    table = {
        "base": "亏损基础正文。" * 30,
        "dup": "亏损基础正文 " * 30,
        "title": "完整报告内容。" * 30,
        "excerpt": "正文披露已违约。" * 30,
        "unmatched": "只有行业观点。" * 30,
    }
    raw = [
        dict(
            infoCode=key,
            title="报告由盈转亏" if key in {"base", "dup", "title"} else "行业报告",
            qtype=1,
            industryName="新行业",
        )
        for key in table
    ]
    (tmp_path / "2026-01-01.json").write_text(
        json.dumps({"items": raw}), encoding="utf-8"
    )
    monkeypatch.setattr(labeling, "NEGATIVE_COUNT", 2)
    monkeypatch.setattr(
        labeling.ReportPdfTextCache,
        "get",
        lambda _, key: ({"excerpt": table[key], "source_url": key}, True),
    )
    rows = labeling.sample_strong_reports(
        [dict(report_id="base", excerpt=table["base"])], 42, 2, tmp_path, tmp_path, []
    )
    assert [(row["report_id"], row["keyword_source"]) for row in rows] == [
        ("title", "title"),
        ("excerpt", "excerpt"),
    ]
    assert all(row["sampling_group"] == "strong_negative" for row in rows)
