from __future__ import annotations

import json
from datetime import date

import pytest

from core.policy_discovery import PolicyDiscoveryLead
from scripts.harvest_policy_cctv import (
    continue_start,
    harvest_range,
    persist_cctv_day,
)


def _lead(title: str = "国务院支持农业发展") -> PolicyDiscoveryLead:
    return PolicyDiscoveryLead(
        lead_id=f"lead-{title}",
        query_date="2026-08-08",
        title=title,
        content="支持农业和汽车产业发展。",
        content_hash="hash",
    )


def test_persist_uses_existing_cctv_list_schema(tmp_path):
    result = persist_cctv_day(
        date(2026, 8, 8),
        output_dir=tmp_path,
        fetcher=lambda _: [_lead()],
    )

    assert result["status"] == "written"
    payload = json.loads((tmp_path / "2026-08-08.json").read_text(encoding="utf-8"))
    assert isinstance(payload, list)
    assert set(payload[0]) == {
        "source",
        "date",
        "title",
        "content",
        "sentiment",
        "bullish_count",
        "bearish_count",
        "sectors",
        "stock_codes",
    }
    assert payload[0]["source"] == "央视新闻"
    assert payload[0]["content"] == "支持农业和汽车产业发展。"


def test_existing_date_is_not_fetched_or_overwritten(tmp_path):
    path = tmp_path / "2026-08-08.json"
    path.write_text("[]", encoding="utf-8")
    called = False

    def should_not_fetch(_):
        nonlocal called
        called = True
        raise AssertionError("existing dates must not be fetched")

    result = persist_cctv_day(
        date(2026, 8, 8),
        output_dir=tmp_path,
        fetcher=should_not_fetch,
    )

    assert result["status"] == "existing"
    assert called is False
    assert path.read_text(encoding="utf-8") == "[]"


def test_harvest_range_counts_written_and_empty_days(tmp_path):
    def fetcher(target):
        return [] if target == date(2026, 8, 9) else [_lead()]

    result = harvest_range(
        date(2026, 8, 8),
        date(2026, 8, 9),
        output_dir=tmp_path,
        fetcher=fetcher,
    )

    assert result == {"written": 1, "existing": 0, "empty": 1}
    assert (tmp_path / "2026-08-08.json").exists()
    assert not (tmp_path / "2026-08-09.json").exists()


def test_continue_start_is_day_after_latest_valid_file(tmp_path):
    (tmp_path / "2026-06-30.json").write_text("[]", encoding="utf-8")
    (tmp_path / "not-a-date.json").write_text("[]", encoding="utf-8")

    assert continue_start(tmp_path) == date(2026, 7, 1)


def test_reverse_range_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="end"):
        harvest_range(date(2026, 8, 9), date(2026, 8, 8), output_dir=tmp_path)
