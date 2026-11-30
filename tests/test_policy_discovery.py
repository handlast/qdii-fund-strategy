from __future__ import annotations

import pytest

from core.policy_discovery import (
    PolicyDiscoveryError,
    fetch_cctv_policy_leads,
)


class _FakeAkShare:
    def __init__(self, rows):
        self.rows = rows
        self.requested_date = None

    def news_cctv(self, *, date):
        self.requested_date = date
        return self.rows


def test_cctv_leads_preserve_text_and_remain_unverified():
    content = "政策正文" * 200
    client = _FakeAkShare(
        [
            {"title": "国务院部署重点工作", "content": content},
            {"title": "国务院部署重点工作", "content": content},
            {"title": "", "content": ""},
        ]
    )

    leads = fetch_cctv_policy_leads("2026-08-08", client=client)

    assert client.requested_date == "20260808"
    assert len(leads) == 1
    lead = leads[0]
    assert lead.content == content
    assert lead.discovery_status == "unverified"
    assert lead.document_status == "discovery_only"
    assert lead.research_only is True
    assert lead.official_evidence is False
    assert lead.requires_official_verification is True
    assert lead.to_dict()["api_name"] == "news_cctv"


def test_cctv_leads_accept_dataframe_like_payload():
    class _Frame:
        def iterrows(self):
            yield 0, {"title": "标题", "content": "正文"}

    leads = fetch_cctv_policy_leads("20260808", client=_FakeAkShare(_Frame()))

    assert [lead.title for lead in leads] == ["标题"]
    assert leads[0].query_date == "2026-08-08"


def test_invalid_date_is_rejected_before_source_call():
    client = _FakeAkShare([])

    with pytest.raises(ValueError, match="target_date"):
        fetch_cctv_policy_leads("not-a-date", client=client)
    assert client.requested_date is None


def test_source_failure_is_explicit():
    class _Broken:
        def news_cctv(self, *, date):
            raise OSError("offline")

    with pytest.raises(PolicyDiscoveryError, match="news_cctv failed"):
        fetch_cctv_policy_leads("20260808", client=_Broken())
