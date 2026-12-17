from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json

import numpy as np
import pandas as pd
import pytest

from scripts import cn_equity_cached as fast_cache
from scripts import cn_equity_research as research


CN = timezone(timedelta(hours=8))


def make_panel(tickers: int = 8, periods: int = 140, seed: int = 7):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2024-01-02", periods=periods)
    frames = []
    for number in range(tickers):
        ticker = f"sh.{600000 + number}"
        noise = rng.normal(0, 0.012, periods)
        close = 10 * np.exp(np.cumsum(noise))
        previous = np.r_[close[0], close[:-1]]
        open_price = previous * (1 + rng.normal(0, 0.003, periods))
        high = np.maximum(open_price, close) * (1 + rng.uniform(0, 0.01, periods))
        low = np.minimum(open_price, close) * (1 - rng.uniform(0, 0.01, periods))
        volume = rng.integers(100_000, 2_000_000, periods).astype(float)
        amount = volume * close
        turn = rng.uniform(0.5, 4.0, periods)
        cap = amount / (turn / 100)
        frames.append(
            pd.DataFrame(
                {
                    "trade_date": dates,
                    "available_at": [
                        datetime(
                            day.year,
                            day.month,
                            day.day,
                            16,
                            tzinfo=CN,
                        )
                        for day in dates
                    ],
                    "ticker": ticker,
                    "raw_open": open_price,
                    "raw_high": high,
                    "raw_low": low,
                    "raw_close": close,
                    "raw_preclose": previous,
                    "adj_factor": 1.0,
                    "volume": volume,
                    "amount": amount,
                    "turn": turn,
                    "float_mkt_cap": cap,
                    "is_st": False,
                    "is_suspended": False,
                    "list_days": np.arange(1, periods + 1),
                    "is_open_limit_up": False,
                    "is_open_limit_down": False,
                }
            )
        )
    return pd.concat(frames, ignore_index=True)


def test_factor_prefix_is_causal():
    panel = make_panel()
    full = research.compute_research_frame(panel, minimum_cross_section=5)
    prefix_panel = panel[panel["trade_date"].le(panel["trade_date"].unique()[99])]
    prefix = research.compute_research_frame(prefix_panel, minimum_cross_section=5)
    cutoff = prefix_panel["trade_date"].max()
    left = full[full["trade_date"].eq(cutoff)].sort_values("ticker").reset_index()
    right = prefix[prefix["trade_date"].eq(cutoff)].sort_values("ticker").reset_index()
    assert left["ticker"].tolist() == right["ticker"].tolist()
    for factor in research.FACTORS:
        assert np.allclose(left[factor], right[factor], atol=1e-12, equal_nan=True)


def test_forward_label_uses_next_open_and_tradability():
    panel = make_panel(tickers=1)
    frame = research.compute_research_frame(panel, minimum_cross_section=3)
    first = frame.iloc[0]
    source = (
        panel[panel["ticker"].eq(first["ticker"])]
        .sort_values("trade_date")
        .reset_index(drop=True)
    )
    position = source.index[source["trade_date"].eq(first["trade_date"])][0]
    buy_open = source.iloc[position + 1]["raw_open"]
    exit_open = source.iloc[position + 6]["raw_open"]
    assert first["forward_ret_5"] == pytest.approx(exit_open / buy_open - 1)
    assert bool(first["buyable_t1"])
    assert bool(first["tradable_h5"])


def test_cross_section_is_winsorized_cap_neutral_and_standardized():
    caps = np.geomspace(10, 10_000, 30)
    base = np.log(caps) * 2 + np.linspace(-0.5, 0.5, 30)
    base[0] = 1_000
    frame = pd.DataFrame(
        {
            "trade_date": pd.Timestamp("2024-06-03"),
            "float_mkt_cap": caps,
            **{f"{factor}_raw": base for factor in research.FACTORS},
        }
    )
    cleaned = research.clean_cross_sections(frame, minimum=10)
    for factor in research.FACTORS:
        values = cleaned[factor].to_numpy()
        assert np.isfinite(values).all()
        assert values.mean() == pytest.approx(0)
        assert values.std() == pytest.approx(1)
        assert abs(np.corrcoef(values, np.log(caps))[0, 1]) < 1e-12


def test_replay_pipeline_ignores_rows_after_cutoff():
    panel = make_panel(tickers=8, periods=120)
    cutoff_date = panel["trade_date"].drop_duplicates().sort_values().iloc[99]
    cutoff = datetime(
        cutoff_date.year, cutoff_date.month, cutoff_date.day, 16, tzinfo=CN
    )
    visible = panel[panel["available_at"].le(cutoff)].copy()
    baseline_research = research.compute_research_frame(
        visible, minimum_cross_section=5
    )
    at_cutoff = baseline_research[baseline_research["trade_date"].eq(cutoff_date)]
    assets = sorted(at_cutoff["ticker"].tolist())
    pipeline = research._replay_pipeline(5)
    context = {
        "assets_by_time": {cutoff.isoformat(): assets},
        "parameters": {"minimum": 5},
    }
    prefix_rows = research._records(visible)
    full_rows = research._records(panel)
    left = pipeline(prefix_rows, context)
    right = pipeline(full_rows, context)
    assert left == right
    assert set(left["signal"]) == {(ticker, cutoff) for ticker in assets}


def test_metrics_include_size_pressure_and_non_overlap():
    panel = make_panel(tickers=12, periods=180)
    frame = research.compute_research_frame(panel, minimum_cross_section=5)
    metrics, periods = research.compute_metrics(
        frame, minimum=5, panel_manifest_sha256="abc"
    )
    assert not periods.empty
    variants = {row["variant"] for row in metrics["results"]}
    assert "all" in variants
    assert "drop_small_cap" in variants
    assert "tradable" in variants
    assert all("non_overlap_n_periods" in row for row in metrics["results"])


def test_vectorized_ic_matches_reference_cross_section_loop():
    frame = research.compute_research_frame(
        make_panel(tickers=12, periods=160), minimum_cross_section=5
    )
    metrics, _ = research.compute_metrics(frame, minimum=5, panel_manifest_sha256="abc")
    result = next(
        row
        for row in metrics["results"]
        if (row["factor"], row["horizon"], row["variant"]) == ("vol_20d", 5, "all")
    )
    reference = []
    for _, section in frame.groupby("trade_date"):
        sample = section[section["vol_20d"].notna() & section["forward_ret_5"].notna()]
        if len(sample) >= 5:
            value = research._spearman(sample["vol_20d"], sample["forward_ret_5"])
            if value is not None:
                reference.append(value)
    assert result["n_periods"] == len(reference)
    assert result["mean_ic"] == pytest.approx(np.mean(reference), abs=1e-12)


def test_lookahead_replay_passes_on_causal_fixture(monkeypatch):
    panel = make_panel(tickers=10, periods=180)
    frame = research.compute_research_frame(panel, minimum_cross_section=5)
    dates = sorted(frame["trade_date"].unique())
    targets = tuple(
        pd.Timestamp(dates[index]).strftime("%Y-%m-%d")
        for index in (20, 40, 60, 80, 100)
    )
    monkeypatch.setattr(research, "LOOKAHEAD_TARGETS", targets)
    result, audits = research.run_lookahead(panel, frame, minimum=5, count=5)
    assert result["status"] == "pass"
    assert len(audits) == 5


def test_research_cache_round_trip_and_safe_cleanup(tmp_path):
    frame = research.compute_research_frame(
        make_panel(tickers=6, periods=100), minimum_cross_section=3
    )
    key = research._research_cache_key("panel-hash", 3)
    research._write_research_cache(tmp_path, key, frame)
    loaded = research._load_research_cache(tmp_path, key)
    assert loaded is not None
    assert len(loaded) == len(frame)
    assert research._load_research_cache(tmp_path, "different") is None

    moved = research.move_cache_to_trash(tmp_path)
    assert moved is not None
    assert moved.is_dir()
    assert not (tmp_path / "cache").exists()


def test_result_cache_is_invalidated_by_input_identity(tmp_path):
    root = tmp_path
    destination = root / "exploratory_results"
    shard = root / "panel_daily" / "year=2024.parquet"
    shard.parent.mkdir(parents=True)
    shard.write_bytes(b"panel")
    manifest = {"shards": {"panel_daily/year=2024.parquet": {"sha256": "abc"}}}
    (root / "manifest_panel.json").write_text(json.dumps(manifest), encoding="utf-8")
    destination.mkdir()
    for name in ("metrics.json", "period_ic.csv", "lookahead.json", "summary.md"):
        (destination / name).write_text("{}\n", encoding="utf-8")
    (destination / "result.json").write_text('{"status":"pass"}\n', encoding="utf-8")
    loaded_manifest, panel_hash = research.load_manifest(root)
    key = research._result_cache_key(panel_hash, 30, 7)
    research._write_result_cache_meta(
        root, destination, loaded_manifest, panel_hash, key
    )
    assert research._load_result_cache(
        root, destination, loaded_manifest, panel_hash, key
    ) == {"status": "pass"}
    fast_key = fast_cache.result_key(panel_hash, 30, 7)
    fast_result = fast_cache.cache_hit(
        root, destination, loaded_manifest, panel_hash, fast_key
    )
    assert fast_result["cache"]["result"] == "fast_hit"

    shard.write_bytes(b"panel-changed")
    assert (
        research._load_result_cache(root, destination, loaded_manifest, panel_hash, key)
        is None
    )
    assert (
        fast_cache.cache_hit(root, destination, loaded_manifest, panel_hash, fast_key)
        is None
    )
