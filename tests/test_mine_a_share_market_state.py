from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd

from scripts import mine_a_share_market_state as state


def _patch_stock_rows(monkeypatch, rows: list[dict[str, object]]) -> None:
    by_date: dict[str, list[dict[str, object]]] = {}
    latest: dict[str, dict[str, object]] = {}
    for row in rows:
        symbol = str(row["symbol"])
        row_date = str(row["date"])
        by_date.setdefault(row_date, []).append(row)
        if symbol not in latest or row_date > str(latest[symbol]["date"]):
            latest[symbol] = row
    monkeypatch.setattr(state, "stock_history_by_date", lambda stock_json_dir=state.STOCK_JSON_DIR: by_date)
    monkeypatch.setattr(state, "stock_latest_rows", lambda stock_json_dir=state.STOCK_JSON_DIR: tuple(latest[k] for k in sorted(latest)))


def _index_frame(last_close: float = 120.0, start: str = "2026-04-06") -> pd.DataFrame:
    dates = pd.bdate_range(start, periods=65)
    closes = [100.0 + i * (last_close - 100.0) / (len(dates) - 1) for i in range(len(dates))]
    return pd.DataFrame(
        {
            "date": dates,
            "open": closes,
            "close": closes,
            "high": [x * 1.01 for x in closes],
            "low": [x * 0.99 for x in closes],
            "volume": [1000.0 + i for i in range(len(dates))],
        }
    )


def test_build_state_contains_required_fields_and_preserves_raw_status(monkeypatch) -> None:
    day = date(2026, 7, 3)
    monkeypatch.setattr(
        state,
        "load_market_factor",
        lambda _: {
            "date": day.isoformat(),
            "advance_ratio": 0.7,
            "pct_above_ma20": 0.6,
            "pct_chg_mean": 1.0,
            "limit_down_count": 2,
            "high_turnover_count": 10,
            "volume_chg": 1.1,
        },
    )
    monkeypatch.setattr(state, "load_index_frame", lambda symbol: _index_frame())
    _patch_stock_rows(
        monkeypatch,
        [
            {"symbol": "000001", "date": day.isoformat(), "amount": 100.0, "volume": 10.0, "turnover": 1.0},
            {"symbol": "000002", "date": day.isoformat(), "amount": 200.0, "volume": 20.0, "turnover": 2.0},
        ],
    )

    payload = state.build_state(day)

    for key in (
        "date",
        "a_share_score",
        "a_share_regime",
        "trend_score",
        "breadth_score",
        "liquidity_score",
        "style_score",
        "risk_score",
        "top_style",
        "data_freshness",
        "stale_symbols",
        "raw_csv_status",
        "components",
    ):
        assert key in payload
    assert payload["raw_csv_status"] == "partially_backfilled"
    assert payload["data_freshness"]["raw_csv_status"] == "partially_backfilled"
    assert payload["data_freshness"]["breadth_status"] == "proxy_not_true_sp500_constituent_breadth"
    assert payload["components"]["breadth"]["is_proxy"] is True


def test_stale_symbols_are_recorded(monkeypatch) -> None:
    day = date(2026, 7, 3)
    monkeypatch.setattr(state, "load_market_factor", lambda _: {"date": day.isoformat(), "advance_ratio": 0.5})
    monkeypatch.setattr(state, "load_index_frame", lambda symbol: _index_frame())
    _patch_stock_rows(
        monkeypatch,
        [
            {"symbol": "000001", "date": day.isoformat(), "amount": 100.0, "volume": 10.0, "turnover": 1.0},
            {"symbol": "000524", "date": "2026-06-23", "amount": 200.0, "volume": 20.0, "turnover": 2.0},
        ],
    )

    payload = state.build_state(day)

    assert payload["data_freshness"]["stock_files"] == 2
    assert payload["data_freshness"]["stock_fresh_to_latest_trading_date"] == 1
    assert payload["stale_symbols"] == [{"symbol": "000524", "last_date": "2026-06-23"}]


def test_missing_inputs_degrade_without_writing_signals(monkeypatch, tmp_path: Path) -> None:
    day = date(2026, 7, 3)
    monkeypatch.setattr(state, "load_market_factor", lambda _: None)
    monkeypatch.setattr(state, "load_index_frame", lambda symbol: pd.DataFrame())
    _patch_stock_rows(monkeypatch, [])

    payload = state.build_state(day)
    out = state.write_state(payload, out_dir=tmp_path)

    saved = json.loads(out.read_text(encoding="utf-8"))
    assert saved["raw_csv_status"] == "partially_backfilled"
    assert saved["data_freshness"]["stock_files"] == 0
    assert saved["warnings"]
    assert not (tmp_path / "fund_dca_012922_today_buy_amount.csv").exists()
    assert not (tmp_path / "fund_dca_021842_today_buy_amount.csv").exists()


def test_official_replay_guard_blocks_mismatch(tmp_path: Path) -> None:
    out = tmp_path / "2026-07-03.json"
    out.write_text(json.dumps({"date": "2026-07-03", "a_share_score": 66.12}), encoding="utf-8")

    try:
        state.official_replay_guard(date(2026, 7, 3), {"a_share_score": 66.13}, out)
    except RuntimeError as exc:
        assert "Refusing to overwrite official" in str(exc)
    else:
        raise AssertionError("official replay guard should block mismatched score")
