from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.prepare_short_term_data import (
    OUTPUT_FIELDS,
    PreparationError,
    SourceSpec,
    _write_csv,
    clean_csv_file,
    deduplicate_rows,
)


def _spec(path: Path, instrument_id: str = "510300") -> SourceSpec:
    return SourceSpec(path, instrument_id, "测试ETF", "test", 0)


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def test_normal_csv_is_sorted_and_standardized(tmp_path: Path) -> None:
    source = _write(
        tmp_path / "normal.csv",
        "date,open,high,low,close,volume,amount\n"
        "2024-01-03,1.02,1.04,1.01,1.03,120,123.6\n"
        "2024-01-02,1.00,1.02,0.99,1.01,100,101.0\n",
    )
    result = clean_csv_file(_spec(source), tmp_path)
    accepted, duplicates = deduplicate_rows(result.accepted_rows, data_root=tmp_path)

    assert [row["date"] for row in accepted] == ["2024-01-02", "2024-01-03"]
    assert accepted[0]["open"] == 1.0
    assert accepted[0]["close"] == 1.01
    assert accepted[0]["volume"] == 100.0
    assert accepted[0]["amount"] == 101.0
    assert result.missing_fields == []
    assert duplicates == []


def test_chinese_columns_map_and_absent_fields_are_not_invented(tmp_path: Path) -> None:
    source = _write(
        tmp_path / "chinese.csv",
        "交易日期,收盘价,成交量\n2024/01/02,1.234,500\n",
    )
    result = clean_csv_file(_spec(source), tmp_path)

    assert len(result.accepted_rows) == 1
    row = result.accepted_rows[0]
    assert row["date"] == "2024-01-02"
    assert row["close"] == 1.234
    assert row["volume"] == 500.0
    assert row["open"] is None
    assert row["high"] is None
    assert row["low"] is None
    assert row["amount"] is None
    assert row["missing_fields"] == "open,high,low,amount"


def test_duplicate_dates_keep_last_and_record_drop(tmp_path: Path) -> None:
    rows = [
        {
            "instrument_id": "510300",
            "date": "2024-01-02",
            "close": 1.0,
            "source_name": "a.csv",
            "source_line": 2,
        },
        {
            "instrument_id": "510300",
            "date": "2024-01-02",
            "close": 1.1,
            "source_name": "b.csv",
            "source_line": 2,
        },
    ]
    accepted, duplicates = deduplicate_rows(rows, data_root=tmp_path)

    assert len(accepted) == 1
    assert accepted[0]["close"] == 1.1
    assert len(duplicates) == 1
    assert duplicates[0]["reason"] == "duplicate_date"
    assert duplicates[0]["source_path"] == "b.csv"


def test_dirty_rows_are_rejected_with_reasons(tmp_path: Path) -> None:
    source = _write(
        tmp_path / "dirty.csv",
        "date,open,high,low,close,volume,amount\n"
        "2024-01-02,1.0,1.2,0.9,1.1,100,110\n"
        "2024-01-03,0,1.1,0.9,1.0,100,100\n"
        "2024-01-04,1.0,0.8,0.9,0.85,100,85\n"
        "2024-01-05,1.0,1.1,0.9,1.2,100,120\n"
        "2024-01-06,1.0,1.1,0.9,,100,100\n"
        "2024-01-07,1.0,1.1,,1.0,100,100\n",
    )
    result = clean_csv_file(_spec(source), tmp_path)

    assert len(result.accepted_rows) == 1
    assert len(result.rejected_rows) == 5
    reasons = [
        reason for row in result.rejected_rows for reason in row["reason"].split(";")
    ]
    assert "nonpositive_price:open" in reasons
    assert "high_below_low" in reasons
    assert "close_outside_low_high" in reasons
    assert "missing_close" in reasons
    assert "missing_low" in reasons


def test_empty_file_and_missing_required_columns_raise(tmp_path: Path) -> None:
    empty = _write(tmp_path / "empty.csv", "date,close\n")
    missing_close = _write(
        tmp_path / "missing_close.csv", "date,open\n2024-01-02,1.0\n"
    )
    missing_date = _write(tmp_path / "missing_date.csv", "close,volume\n1.0,100\n")

    with pytest.raises(PreparationError, match="no data rows"):
        clean_csv_file(_spec(empty), tmp_path)
    with pytest.raises(PreparationError, match="close"):
        clean_csv_file(_spec(missing_close), tmp_path)
    with pytest.raises(PreparationError, match="date"):
        clean_csv_file(_spec(missing_date), tmp_path)


def test_standard_csv_writer_keeps_empty_optional_fields(tmp_path: Path) -> None:
    path = tmp_path / "out.csv"
    _write_csv(
        path,
        OUTPUT_FIELDS,
        [
            {
                "instrument_id": "510300",
                "etf_name": "测试ETF",
                "date": "2024-01-02",
                "open": None,
                "high": None,
                "low": None,
                "close": 1.0,
                "volume": None,
                "amount": None,
                "missing_fields": "open,high,low,volume,amount",
                "source_name": "source.csv",
            }
        ],
    )
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == ",".join(OUTPUT_FIELDS)
    assert lines[1].split(",")[3:7] == ["", "", "", "1.0"]
    assert json.loads(json.dumps({"rows": 1})) == {"rows": 1}
