import json
from pathlib import Path

from scripts.report_laya_health import (
    _collect_reports,
    _distribution,
    _percentile,
    _raw_score_summary,
    _reuse_report_ids,
    _sample_reports,
)


def test_health_distribution_counts_all_five_score_levels() -> None:
    result = _distribution([1, 3, 3, 5])

    assert [item["evidence_score"] for item in result] == [1, 2, 3, 4, 5]
    assert [item["count"] for item in result] == [1, 0, 2, 0, 1]
    assert [item["share_pct"] for item in result] == [25.0, 0.0, 50.0, 0.0, 25.0]


def test_health_sample_is_deterministic_and_bounded() -> None:
    rows = [
        {"report_id": f"r{index}", "published_at": f"2026-08-{index + 1:02d}"}
        for index in range(10)
    ]

    first = _sample_reports(rows, maximum=5, seed=7)
    second = _sample_reports(rows, maximum=5, seed=7)

    assert first == second
    assert len(first) == 5
    assert first == sorted(
        first,
        key=lambda row: (row["published_at"], row["report_id"]),
    )


def test_health_collection_deduplicates_by_report_id(tmp_path: Path) -> None:
    row = {
        "qtype": 1,
        "industryName": "电池",
        "infoCode": "AP-1",
        "publishDate": "2026-08-01 00:00:00.000",
        "orgSName": "某证券",
        "title": "示例研报",
    }
    for name in ("2026-08-01.json", "2026-08-02.json"):
        (tmp_path / name).write_text(
            json.dumps({"date": name[:10], "items": [row]}, ensure_ascii=False),
            encoding="utf-8",
        )

    rows, duplicate_count, unique_count = _collect_reports(
        tmp_path,
        raw_industry="电池",
        window_start="2026-08-01",
        window_end="2026-08-02",
    )

    assert len(rows) == 1
    assert duplicate_count == 1
    assert unique_count == 1


def test_raw_score_summary_reports_required_statistics() -> None:
    rows = [
        {"evidence_raw_score": 1.0},
        {"evidence_raw_score": 2.0},
        {"evidence_raw_score": 3.0},
        {"evidence_raw_score": 4.0},
        {"evidence_raw_score": 5.0},
    ]

    summary = _raw_score_summary(rows)

    assert _percentile([1, 2, 3, 4, 5], 0.8) == 4.2
    assert summary == {
        "count": 5,
        "min": 1.0,
        "max": 5.0,
        "median": 3.0,
        "p80": 4.2,
        "unique_rounded_3dp": 5,
    }


def test_reuse_report_ids_loads_previous_health_report(tmp_path: Path) -> None:
    path = tmp_path / "health.json"
    path.write_text(
        json.dumps(
            {
                "reports": [
                    {"report_id": "a"},
                    {"report_id": "b"},
                ]
            }
        ),
        encoding="utf-8",
    )

    assert _reuse_report_ids(path) == ["a", "b"]
