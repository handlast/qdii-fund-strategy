import csv

import pytest

from scripts.laya_revision_pilot import compare, prepare


def test_pairing_requires_distinct_dates_and_unambiguous_rows(tmp_path):
    path = tmp_path / "20260331.csv"
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            ("股票代码", "报告期", "公告日期", "业绩变动幅度", "业绩变动原因")
        )
        for code, day, rate, reason in (
            ("A", "2026-04-02", 20, "新原因"),
            ("A", "2026-04-01", 10, "旧原因"),
            ("A", "2026-04-02", 20, "新原因"),
            ("B", "2026-04-01", 10, "旧原因"),
            ("B", "2026-04-02", 20, "新原因"),
            ("B", "2026-04-02", 30, "新原因"),
        ):
            writer.writerow((code, "2026-03-31", day, rate, reason))

    result = prepare(tmp_path)
    assert result["multi_date_groups"] == 2
    assert result["single_metric_candidates"] == 1
    assert result["sample"][0]["id"] == "A/2026-03-31"
    assert result["sample"][0]["change_pp"] == "10"


def test_comparison_requires_exact_evidence_and_preserves_equal_budget():
    rows = [{"id": str(n), "new_reason": "原文", "change_pp": str(n)} for n in range(6)]
    labels = {str(n): ["yes" if not n else "no", "原文", "说明"] for n in range(6)}
    predictions = {key: {"choice": label[0]} for key, label in labels.items()}

    result = compare(rows, predictions, labels)["results"]
    assert result["numeric_baseline"]["yes"] == 0
    assert result["numeric_plus_laya"]["yes"] == 1
    assert len(result["numeric_baseline"]["shortlist"]) == 5
    assert len(result["numeric_plus_laya"]["shortlist"]) == 5
    labels["0"][1] = "编造"
    with pytest.raises(ValueError, match="evidence"):
        compare(rows, predictions, labels)
