from __future__ import annotations

import pandas as pd

from scripts import fetch_laya_etf_prices as fetch


def test_sina_symbol_uses_exchange_prefix() -> None:
    assert fetch.sina_symbol("512480") == "sh512480"
    assert fetch.sina_symbol("159611") == "sz159611"


def test_normalize_frame_enforces_price_dates_and_code() -> None:
    raw = pd.DataFrame(
        {
            "date": ["2023-01-03", "2023-01-04"],
            "open": [1.0, 1.1],
            "high": [1.2, 1.2],
            "low": [0.9, 1.0],
            "close": [1.1, 1.2],
            "volume": [10, 20],
            "amount": [100, 200],
        }
    )

    frame = fetch.normalize_frame(
        raw,
        {"etf_code": "512480", "etf_name": "半导体ETF"},
    )

    assert list(frame["etf_code"]) == ["512480", "512480"]
    assert frame["date"].min() == pd.Timestamp("2023-01-03")
