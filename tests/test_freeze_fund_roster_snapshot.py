from __future__ import annotations

import hashlib
import json

from scripts.freeze_fund_roster_snapshot import SnapshotError, build_exact_roster
from scripts.classify_funds import _load_frozen_roster
from core.fund_classification import response_hash


def test_exact_roster_uses_explicit_type_and_keeps_a_c() -> None:
    rows = build_exact_roster(
        [
            {"基金代码": "000001", "基金简称": "示例混合A", "日期": "2026-08-28"},
            {"基金代码": "000002", "基金简称": "示例混合C", "日期": "2026-08-28"},
            {"基金代码": "000003", "基金简称": "名称含偏股但类型未知", "日期": "2026-08-28"},
        ],
        [
            {"代码": "000001", "类型": "混合型-偏股"},
            {"代码": "000002", "类型": "混合型 － 偏股"},
            {"代码": "000003", "类型": "混合型-灵活"},
        ],
        rank_source="rank",
    )
    assert [row["fund_code"] for row in rows] == ["000001", "000002"]
    assert [row["share_class"] for row in rows] == ["A", "C"]


def test_exact_roster_rejects_duplicate_source_codes() -> None:
    try:
        build_exact_roster(
            [{"基金代码": "000001", "基金简称": "A"}, {"基金代码": "000001", "基金简称": "A"}],
            [{"代码": "000001", "类型": "混合型-偏股"}],
            rank_source="rank",
        )
    except SnapshotError as exc:
        assert "duplicate fund code" in str(exc)
    else:  # pragma: no cover - assertion branch
        raise AssertionError("duplicate ranking codes must not be silently merged")


def test_current_fallback_requires_explicit_opt_in(tmp_path) -> None:
    roster = tmp_path / "roster_all_exact_type.csv"
    roster.write_text(
        "fund_code,fund_name,fund_type,share_class,rank,as_of,source,source_type\n"
        "000001,示例混合A,混合型-偏股,A,1,2026-08-28,source,fund_rating_all\n",
        encoding="utf-8",
    )
    roster_sha256 = hashlib.sha256(roster.read_bytes()).hexdigest()
    manifest = {
        "snapshot_id": "fixture",
        "historical_target": {"matched": False},
        "candidates": {"roster_all_exact_type": {"count": 1, "code_hash": response_hash(["000001"])}},
        "artifacts": [{"path": roster.name, "sha256": roster_sha256}],
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    try:
        _load_frozen_roster(roster, allow_current_fallback=False)
    except ValueError as exc:
        assert "historical target" in str(exc)
    else:  # pragma: no cover - assertion branch
        raise AssertionError("current fallback must require explicit opt-in")
    assert len(_load_frozen_roster(roster, allow_current_fallback=True)) == 1
