from __future__ import annotations

from datetime import date

import pytest

from core.official_policy_batch import (
    extract_attachment_urls,
    extract_moa_document_links,
    harvest_moa_policy,
)


INDEX_URL = "https://www.moa.gov.cn/govpublic/37/40/index.htm?id=40"


def test_moa_page_links_are_dated_same_host_documents_only():
    html = """
    <a href="../../YYJ/202607/t20260727_6486193.htm">正式文件</a>
    <a href="https://example.com/not-official.htm">外部链接</a>
    <a href="../../YYJ/202607/index.htm">分类页</a>
    <a href="../../YYJ/202506/t20250601_1.htm">旧文件</a>
    """

    links = extract_moa_document_links(html, INDEX_URL)

    assert [link.published_at for link in links] == ["2026-07-27", "2025-06-01"]
    assert links[0].document_url == (
        "https://www.moa.gov.cn/govpublic/YYJ/202607/t20260727_6486193.htm"
    )


def test_attachment_extraction_keeps_official_document_files():
    document_url = "https://www.moa.gov.cn/govpublic/YYJ/202607/t20260727_6486193.htm"
    html = """
    <a href="../../download/notice.pdf">PDF</a>
    <a href="../../download/table.xlsx?download=1">表格</a>
    <a href="https://example.com/file.pdf">外部文件</a>
    <a href="/govpublic/images/logo.png">图片</a>
    """

    assert extract_attachment_urls(html, document_url) == [
        "https://www.moa.gov.cn/govpublic/download/notice.pdf",
        "https://www.moa.gov.cn/govpublic/download/table.xlsx?download=1",
    ]


def test_batch_rejects_invalid_range_and_limits():
    with pytest.raises(ValueError, match="end"):
        harvest_moa_policy(date(2026, 8, 8), date(2026, 8, 7))
    with pytest.raises(ValueError, match="limits"):
        harvest_moa_policy(date(2026, 8, 1), date(2026, 8, 7), max_pages=0)

