from __future__ import annotations

import pytest

from scripts.prepare_policy_factor_union import (
    PolicyUnionError,
    _build_v7_mapping,
    _merge_mappings,
    _quality_clean,
)


def _record(record_id: str, *, valid: bool = True, mismatch: int = 0) -> dict:
    return {
        "record_id": record_id,
        "status": "completed",
        "validation_ok": valid,
        "evidence_mismatch_count": mismatch,
        "research_only": True,
        "production_allowed": False,
    }


def test_quality_clean_is_fail_closed() -> None:
    rows = [
        _record("good"),
        _record("invalid", valid=False),
        _record("mismatch", mismatch=1),
        {**_record("production"), "production_allowed": True},
    ]

    assert [row["record_id"] for row in _quality_clean(rows)] == ["good"]


def test_v7_mapping_uses_only_high_confidence_target_matches() -> None:
    normalization = [
        {
            "claim_id": "claim-1",
            "target_raw": "种植业补贴",
            "target_type": "industry",
            "target_status": "temporary",
            "matched_subsets": [
                {
                    "subset_id": "seed",
                    "name": "种业",
                    "confidence": "high",
                    "match_field": "target_raw",
                    "sw_secondary": ["种植业"],
                    "sw_industry": ["农林牧渔"],
                    "matched_keywords": ["种植业"],
                },
                {
                    "subset_id": "feed",
                    "name": "饲料",
                    "confidence": "medium",
                    "match_field": "action",
                },
            ],
        }
    ]
    ths = {
        "种植业": {"ths_code": "881101", "ths_name": "种植业与林业"},
        "农林牧渔": {"ths_code": "881101", "ths_name": "种植业与林业"},
    }

    rows = _build_v7_mapping(normalization, ths)

    assert len(rows) == 1
    assert rows[0]["subset_id"] == "seed"
    assert rows[0]["target_id_assigned"] is False
    assert rows[0]["ths_candidates"] == [
        {"source_name": "种植业", "ths_code": "881101", "ths_name": "种植业与林业"},
    ]


def test_v7_mapping_accepts_existing_industry_level_suffix_alias() -> None:
    rows = _build_v7_mapping(
        [
            {
                "claim_id": "claim-animal-health",
                "target_raw": "兽药",
                "target_type": "industry",
                "target_status": "temporary",
                "matched_subsets": [
                    {
                        "subset_id": "vet_drug",
                        "name": "兽药",
                        "confidence": "high",
                        "match_field": "target_raw",
                        "sw_secondary": ["动物保健"],
                        "sw_industry": [],
                    }
                ],
            }
        ],
        {"动物保健Ⅱ": {"ths_code": "881103", "ths_name": "农产品加工"}},
    )

    assert rows[0]["ths_candidates"] == [
        {"source_name": "动物保健", "ths_code": "881103", "ths_name": "农产品加工"}
    ]


def test_mapping_union_rejects_conflicting_ths_candidates() -> None:
    base = {
        "target_raw": "目标",
        "subset_id": "seed",
        "candidate_status": "candidate_only",
        "target_id_assigned": False,
        "ths_candidates": [{"ths_code": "881101"}],
    }

    with pytest.raises(PolicyUnionError, match="conflicting THS candidates"):
        _merge_mappings([base], [{**base, "ths_candidates": [{"ths_code": "881102"}]}])
