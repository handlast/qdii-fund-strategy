import pandas as pd

from scripts.eval_forecast_baseline_ic import (
    aggregate_industry_signal,
    rank_ic,
    summarize,
)


def test_signal_uses_announcement_window_and_minimum_count():
    trading_day = pd.Timestamp("2024-03-29")
    forecasts = pd.DataFrame(
        {
            "股票代码": [
                "000001",
                "000002",
                "000003",
                "000004",
                "000005",
                "000006",
            ],
            "公告日期": [
                "2024-03-29",
                "2024-02-01",
                "2024-01-02",
                "2023-12-30",
                "2024-01-15",
                "2024-02-01",
            ],
            "预告类型": ["预增", "略增", "首亏", "略减", "续盈", "略减"],
            "报告期": ["2099-12-31"] * 6,
        }
    )
    mapping = pd.DataFrame(
        {
            "股票代码": [
                "000001",
                "000002",
                "000003",
                "000004",
                "000005",
                "000006",
            ],
            "ETF代码": ["A", "A", "A", "A", "B", "B"],
        }
    )

    signal = aggregate_industry_signal(forecasts, mapping, trading_day)

    assert signal["A"] == 1 / 3
    assert "B" not in signal.index


def test_rank_ic_stats_and_cross_section_floor():
    signal = pd.Series({"a": 0.1, "b": 0.2, "c": 1.0})
    returns = pd.Series({"a": 0.01, "b": 0.02, "c": 0.10})
    assert rank_ic(signal, returns) == 1.0
    assert pd.isna(rank_ic(signal.iloc[:2], returns.iloc[:2]))

    stats = summarize(pd.Series([0.1, 0.2, -0.1]))
    assert stats["date_count"] == 3
    assert stats["mean_ic"] == stats["ic_std"] * stats["icir"]
    assert stats["win_rate"] == 2 / 3
