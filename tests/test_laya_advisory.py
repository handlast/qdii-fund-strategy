from datetime import date
from decimal import Decimal

from scripts.laya_advisory import assess


def test_advice_uses_only_prior_public_reports_without_claiming_market_surprise():
    as_of = date(2026, 8, 27)
    reports = [
        {
            "report_id": key,
            "title": key,
            "_published_date": day,
            "_evidence_score": Decimal(score),
            "_risk_probability": Decimal("0.10"),
            "_trend_direction": "恶化",
        }
        for key, day, score in (
            ("valid", date(2026, 8, 26), "4.0"),
            ("low", date(2026, 8, 26), "3.0"),
            ("future", as_of, "5.0"),
            ("unmatched", date(2026, 8, 26), "5.0"),
        )
    ]
    sources = {
        key: (date(2026, 8, 26), f"https://pdf.dfcfw.com/pdf/{key}.pdf")
        for key in ("valid", "low")
    }
    result = assess(reports, sources, as_of)

    assert result == assess(reports[:2] + reports[3:], sources, as_of)
    assert result["eligible_public_reports"] == 2
    assert result["rejected_public_source_rows"] == 1
    assert result["recommendation"] == "人工复核"
    assert [row["report_id"] for row in result["recency_baseline"]] == ["low", "valid"]
    assert [row["report_id"] for row in result["review_candidates"]] == ["valid"]
    assert result["review_candidates"][0]["market_surprise"] is None
    assert assess(reports, {}, as_of)["recommendation"] == "证据不足"
