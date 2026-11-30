from __future__ import annotations

import json
from datetime import date

from scripts.freeze_policy_5y_candidates import freeze_candidates, freeze_snapshots, freeze


def _write_jsonl(path, records) -> None:
    path.write_text(
        "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
        encoding="utf-8",
    )


def test_freeze_deduplicates_identical_candidate_and_snapshot_records(tmp_path) -> None:
    candidate = {
        "candidate_id": "c1",
        "document_url": "https://www.gov.cn/zhengce/202201/content_1.htm",
        "published_at": "2022-01-02",
        "source_id": "gov_cn_policy",
        "document_snapshot_id": "c1",
        "research_only": True,
        "official_evidence": False,
    }
    snapshot = {
        "snapshot_id": "c1",
        "source_id": "gov_cn_policy",
        "issuer": "中国政府网",
        "requested_url": candidate["document_url"],
        "final_url": candidate["document_url"],
        "content_hash": "a" * 64,
        "byte_count": 10,
        "media_type": "text/html",
        "http_status": 200,
        "retrieved_at": "2026-08-27T00:00:00+00:00",
        "raw_path": "gov_cn_policy/a.htm",
    }
    candidate_a = tmp_path / "candidate_a.jsonl"
    candidate_b = tmp_path / "candidate_b.jsonl"
    snapshot_a = tmp_path / "snapshot_a.jsonl"
    snapshot_b = tmp_path / "snapshot_b.jsonl"
    _write_jsonl(candidate_a, [candidate])
    _write_jsonl(candidate_b, [candidate])
    _write_jsonl(snapshot_a, [snapshot])
    _write_jsonl(snapshot_b, [snapshot])

    candidates, candidate_conflicts = freeze_candidates(
        [candidate_a, candidate_b], date(2021, 8, 27), date(2026, 8, 27)
    )
    snapshots, snapshot_conflicts = freeze_snapshots([snapshot_a, snapshot_b])

    assert len(candidates) == 1
    assert candidates[0]["candidate_set_version"] == "policy-5y-candidates-v1"
    assert candidate_conflicts == []
    assert len(snapshots) == 1
    assert snapshot_conflicts == []

    stats = freeze(
        [candidate_a],
        [snapshot_a],
        start=date(2021, 8, 27),
        end=date(2026, 8, 27),
        output_dir=tmp_path / "frozen",
    )
    assert stats["candidate_count"] == 1
    assert stats["missing_referenced_snapshots"] == []
    assert (tmp_path / "frozen" / "policy_5y_candidates.v1.jsonl").is_file()


def test_probe_can_explicitly_include_reply_titles(tmp_path, monkeypatch) -> None:
    import core.official_policy_probe as probe

    candidate_path = tmp_path / "candidates.jsonl"
    snapshot_path = tmp_path / "snapshots.jsonl"
    candidate_path.write_text("", encoding="utf-8")
    snapshot_path.write_text("", encoding="utf-8")
    captured = {}

    def fake_select(candidates, **kwargs):
        captured.update(kwargs)
        return []

    monkeypatch.setattr(probe, "select_probe_candidates", fake_select)
    probe.run_official_policy_probe(
        candidate_manifest=candidate_path,
        snapshot_manifest=snapshot_path,
        output_path=tmp_path / "probe.jsonl",
        start=date(2021, 8, 27),
        end=date(2026, 8, 27),
        sample_size=1,
        excluded_title_terms=(),
        chat_fn=lambda **_kwargs: "",
    )

    assert captured["excluded_title_terms"] == ()
