from __future__ import annotations

import json

import pytest

from scripts.harvest_industry_ths_history import (
    TARGET_CODES,
    THSHistoryHarvestError,
    _parse_body,
    _safe_output_root,
)


def _body(code: str = "881118", year: int = 2021) -> bytes:
    payload = {
        "data": ";".join(
            [
                f"{year}0104,1,2,0.5,1.5,10,20",
                f"{year}0105,1.5,2.5,1,2,11,21",
            ]
        )
    }
    return (f"quotebridge({json.dumps(payload)})").encode("utf-8")


def test_declared_js_parser_extracts_only_requested_year_and_close() -> None:
    rows = _parse_body(_body(), code="881118", year=2021)

    assert rows[0]["date"] == "2021-01-04"
    assert rows[0]["sw_code"] == "881118"
    assert rows[0]["close"] == pytest.approx(1.5)
    assert rows[1]["source_year"] == 2021


def test_declared_js_parser_rejects_empty_year_slice() -> None:
    with pytest.raises(THSHistoryHarvestError, match="no valid rows"):
        _parse_body(_body(year=2021), code="881118", year=2022)


def test_harvest_target_set_is_fixed_and_output_is_tmp_only() -> None:
    assert len(TARGET_CODES) == 16
    assert len(set(TARGET_CODES)) == len(TARGET_CODES)
    assert _safe_output_root(__import__("pathlib").Path(r"D:\tmp\round"))
    project_data = (
        __import__("pathlib").Path(__file__).resolve().parents[1] / "data"
    )
    assert not _safe_output_root(project_data)
