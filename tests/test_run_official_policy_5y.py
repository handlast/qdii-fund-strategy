from __future__ import annotations

import json
from datetime import date

from scripts.run_official_policy_5y import count_candidates, write_summary


def test_count_candidates_includes_all_titles_in_window(tmp_path) -> None:
    path = tmp_path / "candidates.jsonl"
    path.write_text(
        "\n".join(
            json.dumps(
                {
                    "candidate_id": str(i),
                    "published_at": published,
                    "title": title,
                },
                ensure_ascii=False,
            )
            for i, (published, title) in enumerate(
                [("2021-08-27", "建议答复"), ("2026-08-27", "普通文件"), ("2020-01-01", "窗口外")]
            )
        )
        + "\n",
        encoding="utf-8",
    )

    assert count_candidates(path, date(2021, 8, 27), date(2026, 8, 27)) == 2


def test_write_summary_marks_research_only(tmp_path) -> None:
    from core.official_policy_probe import ProbeSummary

    path = tmp_path / "nested" / "batch.stats.json"
    summary = ProbeSummary(1, 1, 0, 1, 2, 2, 0, 0, 0, "pause_expansion", "probe.jsonl")
    write_summary(path, summary, candidate_count=1, start=date(2021, 8, 27), end=date(2026, 8, 27))
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["batch_version"] == "official-policy-5y-v8"
    assert data["research_only"] is True
    assert data["production_allowed"] is False
