from __future__ import annotations

from pathlib import Path

import pandas as pd

from scripts.acquire_akshare_holdings import HOLDING_FIELDS, acquire
from core.local_research_store import LocalResearchStore


def test_bounded_adapter_persists_then_reuses_without_fetching_again(
    tmp_path: Path,
) -> None:
    calls: list[tuple[str, str]] = []

    def fetcher(*, symbol: str, date: str) -> pd.DataFrame:
        calls.append((symbol, date))
        return pd.DataFrame(
            [
                {
                    "序号": 1,
                    "股票代码": "600000",
                    "股票名称": "sample",
                    "占净值比例": 10.0,
                    "持股数": 1.0,
                    "持仓市值": 2.0,
                    "季度": f"{date}年4季度股票投资明细",
                }
            ]
        )

    first = acquire(
        ("000006",),
        (2024, 2025),
        store_root=tmp_path / "store",
        round_id="akshare-test-r01",
        authorization_ref="test-authorization",
        source_version="test-v1",
        fetcher=fetcher,
        close_round=True,
    )
    assert first["fetched"] == 2
    assert first["reused"] == 0
    assert first["failed"] == 0
    assert calls == [("000006", "2024"), ("000006", "2025")]
    assert first["verify_errors"] == []

    def should_not_fetch(**_: str) -> pd.DataFrame:
        raise AssertionError("reused observations must not call the source")

    second = acquire(
        ("000006",),
        (2024, 2025),
        store_root=tmp_path / "store",
        round_id="akshare-test-r01",
        authorization_ref="test-authorization",
        source_version="test-v1",
        requested_fields=HOLDING_FIELDS,
        fetcher=should_not_fetch,
        close_round=True,
    )
    assert second["fetched"] == 0
    assert second["reused"] == 2
    assert second["failed"] == 0
    assert LocalResearchStore(tmp_path / "store").counts()["raw_objects"] == 2
