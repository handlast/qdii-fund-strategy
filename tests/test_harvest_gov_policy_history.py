from __future__ import annotations

import json
from datetime import date

from core.official_policy_sources import OfficialPolicySnapshot, SnapshotResult
from scripts.harvest_gov_policy_history import (
    parse_discovery_items,
    select_window_candidates,
    harvest,
)


def test_parse_and_select_government_discovery_items() -> None:
    payload = json.dumps(
        [
            {
                "TITLE": "窗口内文件",
                "URL": "https://www.gov.cn/zhengce/202201/content_123.htm",
                "DOCRELPUBTIME": "2022-01-02",
            },
            {
                "TITLE": "窗口外文件",
                "URL": "https://www.gov.cn/zhengce/202001/content_456.htm",
                "DOCRELPUBTIME": "2020-01-02",
            },
            {
                "TITLE": "缺日期",
                "URL": "https://www.gov.cn/zhengce/202201/content_789.htm",
            },
            {
                "TITLE": "重复文件",
                "URL": "https://www.gov.cn/zhengce/202201/content_123.htm",
                "DOCRELPUBTIME": "2022-01-02",
            },
        ],
        ensure_ascii=False,
    ).encode("utf-8")

    items = parse_discovery_items(payload)
    leads = select_window_candidates(items, date(2021, 8, 27), date(2026, 8, 27))

    assert len(leads) == 1
    assert leads[0].title == "窗口内文件"
    assert leads[0].discovered_at == "2022-01-02"


def test_harvest_writes_research_only_candidate_and_discovery_snapshot(tmp_path) -> None:
    payload = json.dumps(
        [
            {
                "TITLE": "测试政策",
                "URL": "https://www.gov.cn/zhengce/202201/content_123.htm",
                "DOCRELPUBTIME": "2022-01-02",
            }
        ],
        ensure_ascii=False,
    ).encode("utf-8")

    def fake_discovery_fetcher(**_kwargs):
        return payload, "https://www.gov.cn/zhengce/zuixin/ZUIXINZHENGCE.json"

    def fake_downloader(url, **_kwargs):
        snapshot = OfficialPolicySnapshot(
            snapshot_id="snapshot-123",
            source_id="gov_cn_policy",
            issuer="中国政府网",
            requested_url=url,
            final_url=url,
            content_hash="a" * 64,
            byte_count=12,
            media_type="text/html",
            http_status=200,
            retrieved_at="2026-08-27T00:00:00+00:00",
            raw_path="gov_cn_policy/aaaaaaaa.htm",
        )
        return SnapshotResult(snapshot=snapshot, created=True, idempotent=False)

    summary = harvest(
        date(2021, 8, 27),
        date(2026, 8, 27),
        output_dir=tmp_path,
        delay_seconds=0,
        discovery_fetcher=fake_discovery_fetcher,
        downloader=fake_downloader,
        sleep=lambda _seconds: None,
    )

    assert summary.window_candidates == 1
    assert summary.candidates_written == 1
    assert summary.documents_created == 1
    assert summary.failures == 0
    assert summary.truncated is False

    candidate_lines = (tmp_path / "official_policy_candidates.v1.jsonl").read_text(encoding="utf-8").splitlines()
    candidate = json.loads(candidate_lines[0])
    assert candidate["document_url"].endswith("content_123.htm")
    assert candidate["research_only"] is True
    assert candidate["official_evidence"] is False
    assert (tmp_path / "gov_cn_policy_discovery.v1.jsonl").is_file()
