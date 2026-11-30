from pathlib import Path

import pytest

from core.report_pdf_cache import (
    ReportPdfCacheError,
    ReportPdfTextCache,
    clean_first_page_text,
    report_pdf_url,
)


def test_report_pdf_url_uses_verified_eastmoney_asset_route() -> None:
    assert report_pdf_url("AP202608291828664987") == (
        "https://pdf.dfcfw.com/pdf/H3_AP202608291828664987_1.pdf"
    )


def test_clean_first_page_text_skips_header_and_disclaimer() -> None:
    text = """
证券研究报告·行业点评报告
某证券研究所
1 / 5
请务必阅读正文之后的免责声明部分
[T able_Summary] 投资要点
7 月行业收入同比增加 20%，订单金额达到 10 亿元。
◼ 风险提示：需求不及预期。
免责声明
本页不应进入模型输入。
"""

    excerpt = clean_first_page_text(text)

    assert excerpt.startswith("投资要点")
    assert "7 月行业收入同比增加 20%" in excerpt
    assert "证券研究所" not in excerpt
    assert "风险提示" not in excerpt
    assert "需求不及预期" not in excerpt
    assert "免责声明" not in excerpt
    assert len(excerpt) <= 600


def test_clean_first_page_text_cuts_before_risk_section() -> None:
    text = """
投资要点
订单金额同比增长 30%，产能利用率升至 85%。
投资风险：价格竞争可能导致盈利不及预期。
这段内容必须被截断。
"""

    excerpt = clean_first_page_text(text)

    assert excerpt == "投资要点 订单金额同比增长 30%，产能利用率升至 85%。"


def test_clean_first_page_text_fails_closed_without_body_text() -> None:
    text = "证券研究报告\n某证券研究所\n1 / 5\n短页眉。"

    with pytest.raises(ReportPdfCacheError, match="body paragraph"):
        clean_first_page_text(text)


def test_clean_first_page_text_falls_back_to_substantive_paragraph() -> None:
    text = """
电力设备 | 证券研究报告
证券分析师：示例
证书编号：S000000
新能源汽车方面，我们预计需求继续增长，并观察到电池装车量同比增加 20%。
风险提示：需求不及预期。
"""

    excerpt = clean_first_page_text(text)

    assert excerpt.startswith("新能源汽车方面")
    assert "证券分析师" not in excerpt
    assert "证书编号" not in excerpt


def test_pdf_text_cache_reuses_same_report_without_second_fetch(
    tmp_path: Path,
) -> None:
    calls: list[str] = []

    def fake_fetch(url: str) -> bytes:
        calls.append(url)
        return b"%PDF-1.7 fake"

    cache = ReportPdfTextCache(
        tmp_path,
        fetcher=fake_fetch,
        extractor=lambda _: "投资要点 核心数据已经验证。",
    )

    first, first_hit = cache.get("AP202601010000000001")
    second, second_hit = cache.get("AP202601010000000001")

    assert first_hit is False
    assert second_hit is True
    assert calls == ["https://pdf.dfcfw.com/pdf/H3_AP202601010000000001_1.pdf"]
    assert first["excerpt"] == second["excerpt"]
    assert first["pdf_sha256"] == second["pdf_sha256"]
