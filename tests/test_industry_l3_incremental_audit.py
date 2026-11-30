from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.audit_industry_l3_incremental import audit_range, main


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def raw_item(info_code: str, *, qtype: int = 1) -> dict[str, object]:
    return {"infoCode": info_code, "qtype": qtype}


def l3_row(
    info_code: str,
    *,
    dt: str = "2026-08-16",
    direction: str = "看多",
    confidence: str = "normal",
    signals: list[object] | None = None,
    logic: object = "标题支持方向",
    error: str | None = None,
) -> dict[str, object]:
    result: dict[str, object] = {}
    if error is not None:
        result["error"] = error
    else:
        result.update(
            {
                "direction": direction,
                "signals": [] if signals is None else signals,
                "logic": logic,
            }
        )
    return {
        "date": dt,
        "infoCode": info_code,
        "title": "测试研报",
        "result": result,
        "l2": {"confidence": confidence},
    }


def make_dirs(tmp_path: Path) -> tuple[Path, Path]:
    return tmp_path / "raw", tmp_path / "l3"


def test_audit_matches_q1_raw_and_l3_ids_and_is_deterministic(tmp_path: Path) -> None:
    raw_dir, l3_dir = make_dirs(tmp_path)
    write_json(
        raw_dir / "2026-08-16.json",
        {"date": "2026-08-16", "items": [raw_item("A"), raw_item("B"), raw_item("Q2", qtype=2)]},
    )
    write_jsonl(l3_dir / "2026-08-16.jsonl", [l3_row("A"), l3_row("B")])

    first = audit_range(raw_dir, l3_dir, "2026-08-14", "2026-08-16")
    second = audit_range(raw_dir, l3_dir, "2026-08-14", "2026-08-16")

    assert first == second
    assert first["status"] == "PASS"
    assert first["summary"]["q1_rows"] == 2
    assert first["summary"]["l3_rows"] == 2
    assert first["summary"]["matched_rows"] == 2
    assert first["summary"]["q1_dates"] == 1
    assert first["issues"] == []
    assert first["inputs"]["raw_files"][0]["name"] == "2026-08-16.json"
    assert len(first["inputs"]["raw_files"][0]["sha256"]) == 64
    assert first["inputs"]["l3_files"][0]["name"] == "2026-08-16.jsonl"
    assert len(first["inputs"]["l3_files"][0]["sha256"]) == 64
    assert first["inputs"]["raw_manifest_sha256"]
    assert first["inputs"]["l3_manifest_sha256"]
    assert first["report_sha256"]
    assert first["controls"] == {
        "research_only": True,
        "selection_eligible": False,
        "gate_unlock": False,
        "shadow_allowed": False,
        "production_allowed": False,
    }


def test_q2_only_increment_is_explicitly_not_a_q1_l3_increment(tmp_path: Path) -> None:
    raw_dir, l3_dir = make_dirs(tmp_path)
    write_json(
        raw_dir / "2026-08-15.json",
        {"date": "2026-08-15", "items": [raw_item("Q2", qtype=2)]},
    )

    report = audit_range(raw_dir, l3_dir, "2026-08-14", "2026-08-15")

    assert report["status"] == "PASS_NO_Q1_INCREMENT"
    assert report["summary"]["raw_files"] == 1
    assert report["summary"]["q1_rows"] == 0
    assert report["summary"]["l3_rows"] == 0
    assert report["summary"]["q1_dates"] == 0
    assert report["issues"] == []


def test_low_confidence_direction_outlier_is_observation(tmp_path: Path) -> None:
    raw_dir, l3_dir = make_dirs(tmp_path)
    items = [raw_item(f"LOW-{index}") for index in range(12)]
    write_json(raw_dir / "2026-08-16.json", {"date": "2026-08-16", "items": items})
    write_jsonl(
        l3_dir / "2026-08-16.jsonl",
        [l3_row(f"LOW-{index}", direction="中性", confidence="low") for index in range(12)],
    )

    report = audit_range(raw_dir, l3_dir, "2026-08-14", "2026-08-16")

    assert report["status"] == "PASS"
    assert report["issues"] == []
    assert {item["type"] for item in report["observations"]} == {
        "direction_ratio_full_sample"
    }
    daily = report["daily"][0]
    assert daily["direction_eligible_rows"] == 0
    assert daily["direction_excluded_rows"] == 12


def test_large_normal_confidence_direction_outlier_is_hard_issue(tmp_path: Path) -> None:
    raw_dir, l3_dir = make_dirs(tmp_path)
    items = [raw_item(f"NORMAL-{index}") for index in range(12)]
    write_json(raw_dir / "2026-08-16.json", {"date": "2026-08-16", "items": items})
    write_jsonl(
        l3_dir / "2026-08-16.jsonl",
        [l3_row(f"NORMAL-{index}", direction="中性") for index in range(12)],
    )

    report = audit_range(raw_dir, l3_dir, "2026-08-14", "2026-08-16")

    assert report["status"] == "HOLD"
    assert {item["type"] for item in report["issues"]} == {"direction_ratio"}
    assert "confidence=normal" in report["issues"][0]["detail"]


def test_small_daily_eligible_sample_uses_three_date_rolling_window(tmp_path: Path) -> None:
    raw_dir, l3_dir = make_dirs(tmp_path)
    for dt, n, bull in (
        ("2026-08-19", 25, 20),
        ("2026-08-20", 25, 20),
        ("2026-08-21", 6, 0),
    ):
        items = [raw_item(f"{dt}-{index}") for index in range(n)]
        write_json(raw_dir / f"{dt}.json", {"date": dt, "items": items})
        rows = [
            l3_row(f"{dt}-{index}", dt=dt, direction="看多" if index < bull else "中性")
            for index in range(n)
        ]
        write_jsonl(l3_dir / f"{dt}.jsonl", rows)

    report = audit_range(raw_dir, l3_dir, "2026-08-14", "2026-08-21")

    assert report["status"] == "PASS"
    assert report["issues"] == []
    assert report["summary"]["direction_rolling_checks"] == 1
    daily = report["daily"][-1]
    assert daily["direction_check"] == "rolling_eligible"
    assert daily["direction_rolling_q1_dates"] == [
        "2026-08-19",
        "2026-08-20",
        "2026-08-21",
    ]
    assert daily["direction_rolling_eligible_rows"] == 56
    assert daily["direction_rolling_bull_ratio"] == 0.714286


def test_small_daily_eligible_sample_rolling_outlier_is_hard_issue(tmp_path: Path) -> None:
    raw_dir, l3_dir = make_dirs(tmp_path)
    for dt, n, bull in (
        ("2026-08-19", 25, 8),
        ("2026-08-20", 25, 8),
        ("2026-08-21", 6, 0),
    ):
        items = [raw_item(f"{dt}-{index}") for index in range(n)]
        write_json(raw_dir / f"{dt}.json", {"date": dt, "items": items})
        write_jsonl(
            l3_dir / f"{dt}.jsonl",
            [
                l3_row(
                    f"{dt}-{index}",
                    dt=dt,
                    direction="看多" if index < bull else "中性",
                )
                for index in range(n)
            ],
        )

    report = audit_range(raw_dir, l3_dir, "2026-08-14", "2026-08-21")

    assert report["status"] == "HOLD"
    assert {item["type"] for item in report["issues"]} == {"direction_ratio_rolling"}
    assert "q1_dates=2026-08-19,2026-08-20,2026-08-21" in report["issues"][0]["detail"]


def test_missing_l3_rows_and_invalid_direction_hold_the_increment(tmp_path: Path) -> None:
    raw_dir, l3_dir = make_dirs(tmp_path)
    write_json(
        raw_dir / "2026-08-16.json",
        {"date": "2026-08-16", "items": [raw_item("A"), raw_item("B")]},
    )
    write_jsonl(
        l3_dir / "2026-08-16.jsonl",
        [l3_row("A", direction="sideways")],
    )

    report = audit_range(raw_dir, l3_dir, "2026-08-14", "2026-08-16")

    assert report["status"] == "HOLD"
    issue_types = {issue["type"] for issue in report["issues"]}
    assert "missing_l3_info_code" in issue_types
    assert "invalid_direction" in issue_types


def test_date_mismatch_and_missing_raw_file_are_hard_issues(tmp_path: Path) -> None:
    raw_dir, l3_dir = make_dirs(tmp_path)
    write_json(
        raw_dir / "2026-08-16.json",
        {"date": "2026-08-15", "items": [raw_item("A")]},
    )
    write_jsonl(l3_dir / "2026-08-17.jsonl", [l3_row("B", dt="2026-08-17")])

    report = audit_range(raw_dir, l3_dir, "2026-08-14", "2026-08-17")

    assert report["status"] == "HOLD"
    issue_types = {issue["type"] for issue in report["issues"]}
    assert "invalid_raw_date" in issue_types
    assert "missing_raw_file" in issue_types


def test_known_length_deviations_are_reported_as_observations(tmp_path: Path) -> None:
    raw_dir, l3_dir = make_dirs(tmp_path)
    write_json(raw_dir / "2026-08-16.json", {"date": "2026-08-16", "items": [raw_item("A")]})
    write_jsonl(
        l3_dir / "2026-08-16.jsonl",
        [l3_row("A", signals=["一", "二", "三", "四"], logic="这是一段明确超过二十个字的理由内容用于质量观察")],
    )

    report = audit_range(raw_dir, l3_dir, "2026-08-14", "2026-08-16")

    assert report["status"] == "PASS"
    observation_types = {item["type"] for item in report["observations"]}
    assert "logic_over_20" in observation_types
    assert "signals_over_3" in observation_types
    assert report["issues"] == []


def test_cli_emits_json_and_returns_hold_exit_code(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    raw_dir, l3_dir = make_dirs(tmp_path)
    write_json(raw_dir / "2026-08-16.json", {"date": "2026-08-16", "items": [raw_item("A"), raw_item("B")]})
    write_jsonl(l3_dir / "2026-08-16.jsonl", [l3_row("A")])

    exit_code = main(
        [
            "--raw-dir",
            str(raw_dir),
            "--l3-dir",
            str(l3_dir),
            "--since-date",
            "2026-08-14",
            "--end-date",
            "2026-08-16",
        ]
    )

    assert exit_code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "HOLD"
