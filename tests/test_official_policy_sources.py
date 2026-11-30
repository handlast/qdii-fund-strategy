from __future__ import annotations

import json
from datetime import datetime, timezone
from urllib.error import URLError

import pytest

from core.official_policy_sources import (
    OFFICIAL_POLICY_CANDIDATE_MANIFEST,
    OFFICIAL_POLICY_FAILURE_MANIFEST,
    OFFICIAL_POLICY_RAW_DIR,
    OFFICIAL_POLICY_SNAPSHOT_MANIFEST,
    OFFICIAL_POLICY_SOURCES,
    OfficialDownloadError,
    OfficialSourceError,
    download_official_snapshot,
    validate_official_url,
)


def test_official_policy_raw_route_is_canonical():
    assert OFFICIAL_POLICY_RAW_DIR.parts[-3:] == ("raw", "policy", "official")
    assert OFFICIAL_POLICY_SNAPSHOT_MANIFEST == (
        OFFICIAL_POLICY_RAW_DIR / "official_snapshots.v1.jsonl"
    )
    assert OFFICIAL_POLICY_CANDIDATE_MANIFEST == (
        OFFICIAL_POLICY_RAW_DIR / "official_policy_candidates.v1.jsonl"
    )
    assert OFFICIAL_POLICY_FAILURE_MANIFEST == (
        OFFICIAL_POLICY_RAW_DIR / "official_batch_failures.v1.jsonl"
    )


class _Response:
    status = 200

    def __init__(self, body: bytes, url: str, media_type: str = "application/pdf") -> None:
        self._body = body
        self._url = url
        self.headers = {"Content-Type": media_type, "Content-Length": str(len(body))}

    def read(self, size: int = -1) -> bytes:
        if size < 0:
            body, self._body = self._body, b""
            return body
        body, self._body = self._body[:size], self._body[size:]
        return body

    def geturl(self) -> str:
        return self._url

    def close(self) -> None:
        return None


class _Opener:
    def __init__(self, responses: list[object]) -> None:
        self.responses = list(responses)
        self.calls = 0

    def open(self, request, timeout):
        self.calls += 1
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


def test_registry_uses_https_and_allowlisted_hosts():
    for source in OFFICIAL_POLICY_SOURCES:
        assert source.landing_url.startswith("https://")
        assert validate_official_url(source.landing_url, source_id=source.source_id) == source

    with pytest.raises(OfficialSourceError, match="HTTPS"):
        validate_official_url("http://www.gov.cn/zhengce/", source_id="gov_cn_policy")
    with pytest.raises(OfficialSourceError, match="not allow-listed"):
        validate_official_url("https://example.com/policy.pdf", source_id="gov_cn_policy")
    with pytest.raises(OfficialSourceError, match="not allow-listed"):
        validate_official_url("https://malicious.gov.cn/policy.pdf", source_id="gov_cn_policy")
    with pytest.raises(OfficialSourceError, match="credentials"):
        validate_official_url("https://user:pass@www.gov.cn/file.pdf", source_id="gov_cn_policy")


def test_download_is_immutable_and_manifest_is_idempotent(tmp_path):
    url = "https://www.gov.cn/zhengce/example.pdf"
    body = b"%PDF-1.7 official test snapshot"
    opener = _Opener([_Response(body, url)])
    now = lambda: datetime(2026, 8, 8, tzinfo=timezone.utc)

    first = download_official_snapshot(
        url,
        source_id="gov_cn_policy",
        output_dir=tmp_path / "raw",
        opener=opener,
        now=now,
    )
    assert first.created is True
    assert first.snapshot.research_only is True
    assert first.snapshot.official_evidence is False
    assert (tmp_path / "raw" / first.snapshot.raw_path).read_bytes() == body

    second = download_official_snapshot(
        url,
        source_id="gov_cn_policy",
        output_dir=tmp_path / "raw",
        opener=_Opener([_Response(body, url)]),
        now=now,
    )
    assert second.idempotent is True
    manifest = (tmp_path / "raw" / "official_snapshots.v1.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(manifest) == 1
    assert json.loads(manifest[0])["content_hash"] == first.snapshot.content_hash


def test_changed_response_creates_a_new_snapshot_without_overwrite(tmp_path):
    url = "https://www.miit.gov.cn/zwgk/zcwj/example.html"
    first = download_official_snapshot(
        url,
        source_id="miit_policy",
        output_dir=tmp_path,
        opener=_Opener([_Response(b"version 1", url, "text/html")]),
    )
    second = download_official_snapshot(
        url,
        source_id="miit_policy",
        output_dir=tmp_path,
        opener=_Opener([_Response(b"version 2", url, "text/html")]),
    )
    assert first.snapshot.snapshot_id != second.snapshot.snapshot_id
    assert first.snapshot.content_hash != second.snapshot.content_hash
    assert (tmp_path / first.snapshot.raw_path).read_bytes() == b"version 1"
    assert (tmp_path / second.snapshot.raw_path).read_bytes() == b"version 2"
    assert len((tmp_path / "official_snapshots.v1.jsonl").read_text(encoding="utf-8").splitlines()) == 2


def test_transient_source_failure_retries_with_backoff(tmp_path):
    url = "https://www.moa.gov.cn/govpublic/example.pdf"
    opener = _Opener([URLError("temporary"), _Response(b"ok", url)])
    delays: list[float] = []
    result = download_official_snapshot(
        url,
        source_id="moa_policy",
        output_dir=tmp_path,
        opener=opener,
        sleep=delays.append,
    )
    assert result.created is True
    assert opener.calls == 2
    assert delays == [1]


def test_response_over_limit_is_rejected_without_writing(tmp_path):
    url = "https://www.gov.cn/zhengce/large.pdf"
    with pytest.raises(OfficialDownloadError, match="max_bytes"):
        download_official_snapshot(
            url,
            source_id="gov_cn_policy",
            output_dir=tmp_path,
            opener=_Opener([_Response(b"0123456789", url)]),
            max_bytes=5,
        )
    assert list(tmp_path.rglob("*")) == []
