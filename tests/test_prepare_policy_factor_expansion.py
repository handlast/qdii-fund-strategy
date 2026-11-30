from __future__ import annotations

from scripts.prepare_policy_factor_expansion import build_expansion


def test_expansion_is_difference_of_candidates_and_existing_results() -> None:
    candidates = [
        {"candidate_id": "already-v7", "published_at": "2024-01-01", "issuer": "A"},
        {
            "candidate_id": "new",
            "document_snapshot_id": "snapshot-new",
            "published_at": "2025-02-03",
            "issuer": "B",
        },
    ]
    snapshots = [
        {
            "snapshot_id": "snapshot-new",
            "content_hash": "hash-new",
            "raw_path": "does-not-exist.htm",
            "retrieved_at": "2026-08-30T00:00:00+00:00",
        }
    ]

    remaining, summary = build_expansion(
        candidates,
        snapshots,
        [{"candidate_id": "already-v7"}],
        [],
    )

    assert [row["candidate_id"] for row in remaining] == ["new"]
    assert remaining[0]["snapshot_status"] == "missing_or_unverified"
    assert summary["unprocessed_count"] == 1
    assert summary["fixed_extraction_contract"]["prompt_version"] == (
        "official-policy-policy-claim-v7"
    )
