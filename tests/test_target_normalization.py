from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.official_policy_probe import _KNOWN_INDUSTRIES
from scripts.normalize_policy_targets import (
    DEFAULT_DICTIONARY,
    build_normalization_records,
    compute_stats,
    load_dictionary,
    match_claim,
)


def _claim(
    claim_id: str,
    target_raw: str,
    *,
    status: str = "observed",
    target_type: str = "industry",
    action: str = "支持",
    instrument: str = "补贴",
) -> dict:
    return {
        "claim_id": claim_id,
        "doc_id": "doc-1",
        "target_raw": target_raw,
        "target_type": target_type,
        "target_status": "temporary",
        "action": action,
        "instrument": instrument,
        "status": status,
    }


def _record(record_id: str, *claims: dict) -> dict:
    return {"record_id": record_id, "claims": list(claims)}


@pytest.fixture(scope="module")
def dictionary() -> dict:
    return load_dictionary(DEFAULT_DICTIONARY)


def test_dictionary_loads_with_expected_subsets(dictionary):
    subset_ids = [subset["subset_id"] for subset in dictionary["subsets"]]
    assert subset_ids == [
        "agri_machinery", "feed", "seed", "vet_drug", "aquatic", "grain",
        "exhibition", "fishery_enforcement", "fertilizer", "livestock",
        "livestock_disposal", "new_agri_entities", "quality_agri",
        "agri_market", "central_investment",
    ]
    for subset in dictionary["subsets"]:
        assert subset["name"]
        assert subset["keywords"]
        assert len(set(subset["keywords"])) == len(subset["keywords"])


def test_dictionary_sw_industry_within_known_industries(dictionary):
    for subset in dictionary["subsets"]:
        assert set(subset["sw_industry"]) <= set(_KNOWN_INDUSTRIES)


def test_dictionary_rejects_duplicate_subset_id(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text(
        "subsets:\n"
        "  - {subset_id: a, name: A, sw_industry: [农林牧渔], keywords: [x]}\n"
        "  - {subset_id: a, name: B, sw_industry: [农林牧渔], keywords: [y]}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate subset_id"):
        load_dictionary(path)


def test_dictionary_rejects_unknown_sw_industry(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text(
        "subsets:\n"
        "  - {subset_id: a, name: A, sw_industry: [不存在行业], keywords: [x]}\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="outside _KNOWN_INDUSTRIES"):
        load_dictionary(path)


def test_match_claim_high_on_target_raw(dictionary):
    claim = _claim("c-1", "水稻抛秧机", action="提高补贴标准")
    matches = match_claim(claim, dictionary)
    assert [m["subset_id"] for m in matches] == ["agri_machinery"]
    assert matches[0]["confidence"] == "high"
    assert matches[0]["match_field"] == "target_raw"
    assert "水稻抛秧机" in matches[0]["matched_keywords"]


def test_match_claim_medium_on_action_instrument(dictionary):
    claim = _claim("c-2", "养殖动物", action="推广精准饲料配方技术体系")
    matches = match_claim(claim, dictionary)
    assert matches[0]["subset_id"] == "feed"
    assert matches[0]["confidence"] == "medium"
    assert matches[0]["match_field"] == "action"


def test_match_claim_target_only_does_not_use_action_or_instrument(dictionary):
    claim = _claim("c-2", "养殖动物", action="推广精准饲料配方技术体系")

    assert match_claim(claim, dictionary, target_only=True) == []


def test_match_claim_cross_subset_compound_target(dictionary):
    claim = _claim("c-3", "国家级半滑舌鳎原种场")
    matches = match_claim(claim, dictionary)
    assert [m["subset_id"] for m in matches] == ["seed", "aquatic"]


def test_match_claim_unmatched(dictionary):
    claim = _claim("c-4", "不合格产品")
    assert match_claim(claim, dictionary) == []


def test_build_records_skips_non_observed_and_flags_actor(dictionary):
    records = [
        _record(
            "rec-1",
            _claim("c-1", "水稻抛秧机"),
            _claim("c-2", "渔船", status="ambiguous"),
            _claim("c-3", "各地农业农村部门", target_type="actor"),
        )
    ]
    out = build_normalization_records(records, dictionary)
    assert [r["claim_id"] for r in out] == ["c-1", "c-3"]
    assert out[0]["matched_subsets"][0]["subset_id"] == "agri_machinery"
    assert out[1]["actor_claim"] is True
    assert out[1]["matched_subsets"] == []


def test_record_id_is_deterministic(dictionary):
    claim = _claim("c-1", "水稻抛秧机")
    first = build_normalization_records([_record("r", claim)], dictionary)
    second = build_normalization_records([_record("r", claim)], dictionary)
    assert first[0]["record_id"] == second[0]["record_id"]
    assert first[0]["record_id"].startswith("tnorm:")


def test_compute_stats_coverage(dictionary):
    records = [
        {"actor_claim": False, "matched_subsets": [{"subset_id": "agri_machinery", "confidence": "high", "matched_keywords": ["水稻抛秧机"]}], "target_raw": "水稻抛秧机"},
        {"actor_claim": False, "matched_subsets": [], "target_raw": "纸质材料"},
        {"actor_claim": False, "matched_subsets": [{"subset_id": "feed", "confidence": "medium", "matched_keywords": ["饲料"]}], "target_raw": "标准化规模养殖方式"},
        {"actor_claim": True, "matched_subsets": [], "target_raw": "各地农业农村部门"},
    ]
    stats = compute_stats(records, dictionary)
    assert stats["total_claims"] == 4
    assert stats["actor_claims"] == 1
    assert stats["matched_claims"] == 2
    assert stats["high_confidence_claims"] == 1
    assert stats["medium_only_claims"] == 1
    assert stats["unmatched_claims"] == 1
    assert stats["coverage_pct"] == 66.7
    assert stats["per_subset"]["agri_machinery"]["claim_count"] == 1
    assert stats["top_unmatched_targets"] == [{"target_raw": "纸质材料", "count": 1}]


def test_compute_stats_excludes_actor_matches_from_coverage(dictionary):
    records = [
        {
            "actor_claim": True,
            "matched_subsets": [
                {
                    "subset_id": "agri_machinery",
                    "confidence": "high",
                    "matched_keywords": ["农机"],
                }
            ],
            "target_raw": "农业农村部门",
        },
        {"actor_claim": False, "matched_subsets": [], "target_raw": "纸质材料"},
    ]

    stats = compute_stats(records, dictionary)

    assert stats["actor_claims"] == 1
    assert stats["matched_claims"] == 0
    assert stats["high_confidence_claims"] == 0
    assert stats["medium_only_claims"] == 0
    assert stats["unmatched_claims"] == 1
    assert stats["coverage_pct"] == 0.0
    assert stats["per_subset"]["agri_machinery"]["claim_count"] == 0


def test_main_writes_jsonl_and_stats(tmp_path, dictionary):
    manifest = tmp_path / "probe.jsonl"
    manifest.write_text(
        json.dumps(_record("rec-1", _claim("c-1", "假、劣兽药")), ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    dict_path = tmp_path / "dict.yaml"
    dict_path.write_text(Path(DEFAULT_DICTIONARY).read_text(encoding="utf-8"), encoding="utf-8")
    prefix = tmp_path / "probe.target_normalization.v1"

    from scripts.normalize_policy_targets import main

    assert main(["--manifest", str(manifest), "--dictionary", str(dict_path), "--output-prefix", str(prefix)]) == 0
    lines = (tmp_path / "probe.target_normalization.v1.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["matched_subsets"][0]["subset_id"] == "vet_drug"
    stats = json.loads((tmp_path / "probe.target_normalization.v1.stats.json").read_text(encoding="utf-8"))
    assert stats["matched_claims"] == 1
    assert stats["coverage_pct"] == 100.0
