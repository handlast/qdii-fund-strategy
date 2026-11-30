from __future__ import annotations

import pytest

from scripts.prepare_ths_extended_research import (
    THSExtendedPreparationError,
    merge_close_rows,
)


def test_merge_close_rows_accepts_equal_overlap_and_sorts() -> None:
    rows = merge_close_rows(
        {
            "881118|2021-01-03": {"date": "2021-01-03", "close": 1.0, "sw_code": "881118"},
        },
        {
            "881118|2021-01-03": {"date": "2021-01-03", "close": 1.0, "sw_code": "881118"},
            "881118|2023-01-03": {"date": "2023-01-03", "close": 2.0, "sw_code": "881118"},
        },
    )

    assert [row["date"] for row in rows] == ["2021-01-03", "2023-01-03"]


def test_merge_close_rows_rejects_conflicting_overlap() -> None:
    with pytest.raises(THSExtendedPreparationError, match="conflicting close overlap"):
        merge_close_rows(
            {"881118|2021-01-03": {"date": "2021-01-03", "close": 1.1, "sw_code": "881118"}},
            {"881118|2021-01-03": {"date": "2021-01-03", "close": 1.0, "sw_code": "881118"}},
        )
