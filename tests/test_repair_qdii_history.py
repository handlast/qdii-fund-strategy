from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from scripts import repair_qdii_history as repair


def test_candidate_inventory_requires_explicit_qdii_name_and_is_stable(tmp_path: Path) -> None:
    names = tmp_path / "fund_names.json"
    names.write_text(
        json.dumps(
            {
                "000002": "普通股票基金",
                "000001": "QDII A",
                "000003": "QDII-FOF B",
            }
        ),
        encoding="utf-8",
    )
    universe = tmp_path / "funds_universe.csv"
    universe.write_text(
        "fund_code,fund_name\n000004,另一个(QDII)\n000002,普通指数\n",
        encoding="utf-8",
    )
    candidates = repair.discover_qdii_candidates(names, universe, tmp_path / "nav")

    assert [item["fund_code"] for item in candidates] == [
        "000001",
        "000003",
        "000004",
    ]
    assert candidates[0]["name_sources"] == [str(names)]
    assert candidates[-1]["name_sources"] == [str(universe)]


def test_batch_selection_is_fixed_and_capped() -> None:
    candidates = [{"fund_code": f"{index:06d}", "fund_name": "QDII"} for index in range(75)]
    first = repair.select_batch(candidates, batch_index=0, batch_size=50)
    second = repair.select_batch(list(reversed(candidates)), batch_index=1, batch_size=50)

    assert len(first) == 50
    assert [row["fund_code"] for row in first] == [f"{index:06d}" for index in range(50)]
    assert [row["fund_code"] for row in second] == [f"{index:06d}" for index in range(50, 75)]
    with pytest.raises(ValueError, match="between 1 and 50"):
        repair.select_batch(candidates, batch_index=0, batch_size=51)


def test_local_history_hint_only_prioritizes_candidate_order() -> None:
    candidates = [
        {"fund_code": "000002", "fund_name": "QDII", "local_hint": {"rows": 100}},
        {"fund_code": "000001", "fund_name": "QDII", "local_hint": {"rows": 2_000}},
        {"fund_code": "000003", "fund_name": "QDII", "local_hint": {}},
    ]
    assert [item["fund_code"] for item in repair.rank_candidates(candidates)] == [
        "000001",
        "000002",
        "000003",
    ]


def test_manifest_keeps_unit_and_acc_assignments_separate() -> None:
    selected = [{"fund_code": "000001", "fund_name": "测试(QDII)"}]
    manifest = repair.build_manifest(selected, run_id="r1", inventory_hash="a" * 64)
    target = manifest["targets"][0]

    assert target["source_id"] == repair.SOURCE_ID
    assert target["allowed_hosts"] == [repair.EASTMONEY_HOST]
    assert target["interface_parser"]["array_field_map"]["Data_netWorthTrend"]["nav_field"] == "unit_nav"
    assert target["interface_parser"]["array_field_map"]["Data_ACWorthTrend"]["nav_field"] == "acc_nav"
    assert "adjusted_nav" not in json.dumps(target["interface_parser"])
    assert manifest["gate_unlock"] is False
    assert manifest["optimization_allowed"] is False


def _fake_record(code: str, *, body_hash: str = "a" * 64, count: int = 1_260) -> dict[str, object]:
    observations: list[dict[str, object]] = []
    first = date(2018, 1, 1)
    for index in range(count):
        raw_date = (first + timedelta(days=index * 2)).isoformat()
        observations.append(
            {
                "fund_code": code,
                "date": raw_date,
                "raw_value": "1.0000",
                "value": 1.0,
                "nav_field": "unit_nav",
                "raw_field_name": "Data_netWorthTrend.y",
                "response_sha256": body_hash,
                "observation_status": "INTERFACE_EXPLICIT_OBSERVED",
            }
        )
    observations.append(
        {
            "fund_code": code,
            "date": "2018-01-01",
            "raw_value": "1.0000",
            "nav_field": "acc_nav",
            "raw_field_name": "Data_ACWorthTrend.[1]",
            "response_sha256": body_hash,
            "observation_status": "INTERFACE_EXPLICIT_OBSERVED",
        }
    )
    return {
        "fund_code": code,
        "outcome": "FETCHED_HOST_VERIFIED",
        "http_status": 200,
        "body_sha256": body_hash,
        "final_url": f"https://{repair.EASTMONEY_HOST}/pingzhongdata/{code}.js",
        "retrieved_at_utc": "2026-08-03T00:00:00Z",
        "interface_observation_status": "INTERFACE_EXPLICIT_OBSERVED",
        "interface_response_hash_status": "VERIFIED",
        "interface_response_sha256": [body_hash],
        "interface_observations": observations,
    }


def test_staging_only_copies_unit_nav_and_accepts_earliest_available_history(tmp_path: Path) -> None:
    fetch = tmp_path / "fetch"
    fetch.mkdir()
    record = _fake_record("000001")
    (fetch / "fetch_records.json").write_text(json.dumps([record]), encoding="utf-8")
    staging = tmp_path / "staging"

    result = repair.stage_records(
        fetch,
        staging,
        [{"fund_code": "000001", "fund_name": "测试(QDII)"}],
    )

    assert result["staged_count"] == 1
    assert result["rejected_count"] == 0
    csv_path = staging / "000001.csv"
    assert csv_path.read_text(encoding="utf-8").splitlines()[0] == "date,unit_nav"
    metadata = json.loads((staging / "000001.metadata.json").read_text(encoding="utf-8"))
    assert metadata["return_basis"] == repair.RESEARCH_BASIS
    assert metadata["acc_nav_research_only"] is False
    assert metadata["adjusted_nav_semantics_proven"] is False
    assert metadata["sha256"] == hashlib.sha256(csv_path.read_bytes()).hexdigest()
    assert result["research_only"] is True
    assert result["gate_unlock"] is False

    replay = repair.stage_records(
        fetch,
        tmp_path / "staging_replay",
        [{"fund_code": "000001", "fund_name": "测试(QDII)"}],
    )
    assert replay["staged_hash"] == result["staged_hash"]


def test_staging_accepts_short_history_from_earliest_record(tmp_path: Path) -> None:
    fetch = tmp_path / "fetch"
    fetch.mkdir()
    record = _fake_record("000003", count=2)
    (fetch / "fetch_records.json").write_text(json.dumps([record]), encoding="utf-8")

    result = repair.stage_records(
        fetch,
        tmp_path / "staging",
        [{"fund_code": "000003", "fund_name": "短历史(QDII)"}],
    )

    assert result["staged_count"] == 1
    metadata = json.loads(
        (tmp_path / "staging" / "000003.metadata.json").read_text(encoding="utf-8")
    )
    assert metadata["coverage_start"] == "2018-01-01"
    assert metadata["coverage_end"] == "2018-01-03"
    assert metadata["row_count"] == 2


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("empty", "UNIT_NAV_OBSERVATIONS_EMPTY"),
        ("hash", "RESPONSE_HASH_NOT_VERIFIED"),
        ("duplicate", "DATE_NOT_STRICTLY_INCREASING"),
    ],
)
def test_staging_rejects_incomplete_or_unverified_history(
    tmp_path: Path, change: str, reason: str
) -> None:
    fetch = tmp_path / "fetch"
    fetch.mkdir()
    record = _fake_record("000002", count=0 if change == "empty" else 1_260)
    if change == "hash":
        record["interface_response_hash_status"] = "MISMATCH"
    if change == "duplicate":
        observations = list(record["interface_observations"])
        observations[10]["date"] = observations[9]["date"]
        record["interface_observations"] = observations
    (fetch / "fetch_records.json").write_text(json.dumps([record]), encoding="utf-8")

    result = repair.stage_records(
        fetch,
        tmp_path / "staging",
        [{"fund_code": "000002", "fund_name": "测试(QDII)"}],
    )

    assert result["staged_count"] == 0
    assert result["rejected"]["000002"]["reasons"]
    assert reason in result["rejected"]["000002"]["reasons"]


def _write_reusable_fetch_run(
    root: Path, *, body: bytes = b"immutable response", body_hash: str | None = None
) -> Path:
    body_dir = root / "bodies"
    body_dir.mkdir(parents=True)
    body_path = body_dir / "target.bin"
    body_path.write_bytes(body)
    record = {
        "fund_code": "000001",
        "outcome": "FETCHED_HOST_VERIFIED",
        "body_bytes": len(body),
        "body_sha256": body_hash or hashlib.sha256(body).hexdigest(),
        "body_path": "bodies/target.bin",
    }
    (root / "fetch_records.json").write_text(
        json.dumps([record]), encoding="utf-8"
    )
    (root / "run_manifest.json").write_text(
        json.dumps({"repo_writes": [], **repair.CONTROLS}), encoding="utf-8"
    )
    return root


@pytest.mark.parametrize("tamper", ["missing", "hash"])
def test_reused_fetch_run_revalidates_body_file_and_hash(
    tmp_path: Path, tamper: str
) -> None:
    root = tmp_path / "fetch"
    _write_reusable_fetch_run(root)
    if tamper == "missing":
        (root / "bodies" / "target.bin").unlink()
    else:
        (root / "bodies" / "target.bin").write_bytes(b"tampered response")

    with pytest.raises(ValueError, match="reused fetch body"):
        repair._load_reused_fetch_roots([root])
