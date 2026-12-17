import json

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import pytest

from core.backtest.replay import sha256_file
from scripts import build_cn_equity_panel as panel


def bars(ticker, dates, closes, references, *, suspended=()):
    rows = []
    for i, (day, close, reference) in enumerate(
        zip(dates, closes, references, strict=True)
    ):
        halted = i in suspended
        rows.append(
            [
                day.date().isoformat(),
                ticker,
                close,
                close,
                close,
                close,
                reference,
                "0" if halted else "1000",
                "0" if halted else "10000",
                "3",
                "" if halted else "2",
                "0" if halted else "1",
                "0",
            ]
        )
    return pd.DataFrame(rows, columns=panel.RAW_FIELDS.split(","))


def test_causal_adjustment_keeps_past_prefix_and_suspension_estimate():
    dates = pd.bdate_range("2024-06-17", periods=5)
    raw = bars(
        "sh.600519",
        dates,
        [120, 120, 100, 105, 55],
        [None, 120, 100, 100, 52.5],
        suspended=[1],
    )
    complete = panel.normalize_history(raw, "sh.600519", dates[0], dates)
    prefix = panel.normalize_history(raw.iloc[:4], "sh.600519", dates[0], dates)
    pd.testing.assert_frame_equal(complete.iloc[:4], prefix)
    assert complete["adj_factor"].tolist() == pytest.approx([1, 1, 1.2, 1.2, 2.4])
    assert complete["float_mkt_cap"].tolist() == pytest.approx(
        [6000000, 6000000, 5000000, 5250000, 2750000]
    )
    assert complete["is_suspended"].tolist() == [False, True, False, False, False]
    assert complete["available_at"].iloc[2].isoformat() == "2024-06-19T16:00:00+08:00"
    assert complete["list_days"].tolist() == [1, 2, 3, 4, 5]


def test_gap_or_adjusted_source_is_rejected():
    dates = pd.bdate_range("2024-06-17", periods=3)
    raw = bars("sh.600519", dates, [10, 10, 10], [10, 10, 10])
    with pytest.raises(panel.SourceEvidenceError, match="missing session"):
        panel.normalize_history(raw.iloc[[0, 2]], "sh.600519", dates[0], dates)
    with pytest.raises(panel.SourceEvidenceError, match="adjustment basis"):
        panel.normalize_history(
            raw.assign(adjustflag="2"), "sh.600519", dates[0], dates
        )


def test_history_can_start_at_panel_boundary_without_resetting_list_days():
    dates = pd.bdate_range("2024-06-17", periods=5)
    raw = bars("sh.600519", dates, [10] * 5, [10] * 5)
    frame = panel.normalize_history(
        raw.iloc[2:],
        "sh.600519",
        dates[0],
        dates,
        start=dates[2].date().isoformat(),
    )
    assert frame["trade_date"].min() == dates[2]
    assert frame["list_days"].tolist() == [3, 4, 5]
    assert frame["adj_factor"].tolist() == [1, 1, 1]


@pytest.mark.parametrize(
    ("ticker", "day", "st", "rate"),
    [
        ("sh.600519", "2026-07-03", True, 5),
        ("sh.600519", "2026-07-06", True, 10),
        ("sz.000001", "2026-07-06", True, 10),
        ("sz.300001", "2020-08-21", False, 10),
        ("sz.300001", "2020-08-24", True, 20),
        ("sz.300156", "2020-08-24", True, 10),
        ("sh.688981", "2021-01-04", True, 20),
        ("bj.920002", "2026-12-01", False, 30),
    ],
)
def test_price_limit_regime_uses_board_date_and_status(ticker, day, st, rate):
    day = pd.Timestamp(day)
    price = 10 + rate / 10
    raw = pd.DataFrame(
        {
            "trade_date": [day],
            "list_days": [250],
            "is_st": pd.array([st], dtype="boolean"),
            "is_suspended": pd.array([False], dtype="boolean"),
            "raw_preclose": [10],
            "raw_open": [price],
            "raw_high": [price],
            "raw_low": [price],
            "raw_close": [price],
        }
    )
    row = panel.limit_labels(raw, ticker, day - pd.Timedelta(days=500)).iloc[0]
    assert row["limit_state"] == "standard"
    assert row["upper_limit"] == price
    assert row["is_one_word_up"]
    assert row["is_open_limit_up"]
    assert not row["is_one_word_down"]


def test_half_up_unrestricted_and_unknown_limits():
    assert panel.limit_prices(1.05, 10) == (1.16, 0.95)
    dates = pd.bdate_range("2024-06-17", periods=2)
    raw = bars("sh.688981", dates, [17, 21], [10, 17])
    output = panel.normalize_history(raw, "sh.688981", dates[0], dates)
    assert output["limit_state"].tolist() == ["unrestricted", "unrestricted"]
    assert not output["is_one_word_up"].any()
    labeled = output.assign(list_days=250)
    older = panel.limit_labels(labeled, "sh.688981", pd.Timestamp("2020-07-16"))
    assert older["limit_state"].tolist() == ["unknown", "unknown"]
    assert older["is_limit_up"].isna().all()


class Response:
    error_code = "0"
    error_msg = "success"

    def __init__(self, rows, fields, *, stalled=False):
        self.fields = fields
        self.rows = iter(rows)
        self.data = rows if stalled else []

    def next(self):
        self.row = next(self.rows, None)
        return self.row is not None

    def get_row_data(self):
        return self.row


def test_result_iterator_rejects_sdk_silent_page_failure():
    from baostock.common.contants import BAOSTOCK_PER_PAGE_COUNT

    partial = Response([["x"]] * BAOSTOCK_PER_PAGE_COUNT, ["code"], stalled=True)
    with pytest.raises(panel.SourceEvidenceError, match="did not finish paging"):
        panel.records(partial, "stock_basic", {"code"})


def test_month_end_union_keeps_delisted_and_short_lifetime_entries(tmp_path):
    class Source:
        def query_trade_dates(self, start, end):
            return Response(
                [["2018-01-31", "1"], ["2018-02-28", "1"]],
                ["calendar_date", "is_trading_day"],
            )

        def query_all_stock(self, day):
            ticker = "sh.600519" if day == "2018-01-31" else "sz.000001"
            return Response([[ticker, "1"]], ["code", "tradeStatus"])

        def query_stock_basic(self):
            return Response(
                [
                    ["sh.600519", "贵州茅台", "1", "2001-08-27", "2018-02-12"],
                    ["sz.000001", "平安银行", "1", "1991-04-03", ""],
                    ["sz.000002", "万科A", "1", "2018-02-01", "2018-02-12"],
                ],
                ["code", "code_name", "type", "ipoDate", "outDate"],
            )

    universe, _, evidence = panel.discover(
        Source(), tmp_path, "2018-01-01", "2018-02-28"
    )
    assert set(universe["ticker"]) == {"sh.600519", "sz.000001", "sz.000002"}
    assert universe["delisted_in_window"].sum() == 2
    assert evidence["basic_only_tickers"] == 1


def test_parquet_manifest_dates_sorting_and_hashes(tmp_path):
    dates = pd.DatetimeIndex(["2023-12-29", "2024-01-02"])
    tickers = ["sz.000001", "sh.600519"]
    universe = pd.DataFrame(
        {
            "ticker": tickers,
            "delisted_in_window": [False, True],
            "board": ["main", "main"],
        }
    )
    stale = tmp_path / "panel_daily" / "year=2022.parquet"
    stale.parent.mkdir(parents=True)
    stale.write_bytes(b"stale")
    histories = [
        (
            ticker,
            panel.normalize_history(
                bars(ticker, dates, [10, 11], [9, 10]), ticker, dates[0], dates
            ),
        )
        for ticker in tickers
    ]
    manifest = panel.publish_panel(
        tmp_path,
        universe,
        dates,
        histories,
        start="2023-12-29",
        end="2024-01-02",
        metadata={"scope": "fixture"},
    )
    assert manifest == json.loads(
        (tmp_path / "manifest_panel.json").read_text(encoding="utf-8")
    )
    assert set(manifest["shards"]) == {
        "panel_daily/year=2023.parquet",
        "panel_daily/year=2024.parquet",
    }
    assert manifest["observations"]["rows"] == 4
    for relative, record in manifest["shards"].items():
        path = tmp_path / relative
        assert record["sha256"] == sha256_file(path)
        arrow = pq.ParquetFile(path).read()
        assert arrow["ticker"].to_pylist() == sorted(tickers)
        assert str(arrow["trade_date"].type) == "date32[day]"
        assert str(arrow["available_at"].type).endswith("tz=+08:00]")
        assert np.allclose(arrow["adj_factor"].to_numpy(), 1)
    assert not stale.exists()
    assert len(list((tmp_path / "cache_trash").glob("stale-shards-*"))) == 1


def test_failed_publication_preserves_previous_json(tmp_path, monkeypatch):
    target = tmp_path / "manifest_panel.json"
    panel.write_json(target, {"old": True})

    def fail(*_):
        raise OSError("interrupted before atomic replacement")

    monkeypatch.setattr(panel.os, "replace", fail)
    with pytest.raises(OSError, match="interrupted"):
        panel.write_json(target, {"new": True})
    assert json.loads(target.read_text(encoding="utf-8")) == {"old": True}
    assert sorted(tmp_path.iterdir()) == [target]


def test_full_download_requires_verified_mixed_smoke(tmp_path):
    with pytest.raises(panel.SourceEvidenceError, match="requires both mixed smoke"):
        panel.build(tmp_path, start=panel.START, end=panel.END, scope="full")


def test_ticker_cache_appends_only_missing_dates(tmp_path, monkeypatch):
    dates = pd.bdate_range("2024-06-17", periods=3)
    path = tmp_path / "sh.600519.parquet"
    panel.write_parquet(path, bars("sh.600519", dates[:2], [10, 10], [10, 10]))
    calls = []

    def fake_query(source, ticker, start, end):
        calls.append((source, ticker, start, end))
        return bars(ticker, dates[2:], [10], [10])

    monkeypatch.setattr(panel, "query_history", fake_query)
    source = object()
    panel.prefetch_histories(
        [
            {
                "ticker": "sh.600519",
                "query_start": dates[0].date().isoformat(),
                "target_last_session": dates[-1].date().isoformat(),
                "end": dates[-1].date().isoformat(),
                "path": str(path),
            }
        ],
        source,
    )
    assert calls == [
        (
            source,
            "sh.600519",
            dates[2].date().isoformat(),
            dates[-1].date().isoformat(),
        )
    ]
    assert pd.read_parquet(path)["date"].tolist() == [
        day.date().isoformat() for day in dates
    ]


def test_cache_directory_migrates_legacy_end_suffix(tmp_path, monkeypatch):
    monkeypatch.setattr(panel, "version", lambda _: "0.9.4")
    legacy = tmp_path / "raw_cache" / "baostock-0.9.4_2018-01-01_2025-12-31" / "bars"
    legacy.mkdir(parents=True)
    (legacy / "sh.600519.parquet").write_bytes(b"cached")
    current = panel.cache_directory(tmp_path, "2018-01-01", "2026-12-01")
    assert current.name == "baostock-0.9.4_2018-01-01"
    assert (current / "bars" / "sh.600519.parquet").read_bytes() == b"cached"
    assert not legacy.parent.exists()
