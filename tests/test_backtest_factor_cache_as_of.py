"""Synthetic tests: factor-cache snapshot chronology prevents look-ahead scoring."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from core.backtest.data import (
    BacktestData,
    factor_snapshot_is_visible,
    resolve_factor_snapshot_metadata,
)
from core.backtest.select import select_by_factor
from core.factor_cache import FactorPanelCache


def _snap(
    valuation: str,
    publication: str,
    available: str,
    computation: str,
) -> dict[str, str]:
    return {
        "valuation_date": valuation,
        "publication_date": publication,
        "available_date": available,
        "computation_date": computation,
    }


def _make_cache(
    *,
    funds: list[str],
    dates: list[str],
    factors: dict[str, dict[str, dict[str, float]]],
    meta: dict[str, dict[str, Any]],
) -> FactorPanelCache:
    """Build an in-memory FactorPanelCache (no disk, no real cache rewrite)."""
    cache = FactorPanelCache()
    fund_arr = np.array(funds, dtype=object)
    date_arr = np.array(dates, dtype=object)
    factor_names = list(factors.keys())
    data = np.full((len(funds), len(dates), len(factor_names)), np.nan, dtype=np.float64)
    for k, fname in enumerate(factor_names):
        panel = factors[fname]
        for j, dt in enumerate(dates):
            if dt not in panel:
                continue
            for i, code in enumerate(funds):
                if code in panel[dt]:
                    data[i, j, k] = float(panel[dt][code])
    cache._funds = fund_arr
    cache._dates = date_arr
    cache._factors = np.array(factor_names, dtype=object)
    cache._data = data
    cache._meta = {str(k): dict(v) for k, v in meta.items()}
    cache._built_at = 0.0
    return cache


def _data_with_cache(cache: FactorPanelCache) -> BacktestData:
    data = BacktestData()
    data.factor_cache = cache
    return data


# ── unit: visibility helpers ────────────────────────────────────────────────


def test_panel_key_before_as_of_but_available_in_future_rejected() -> None:
    snap = _snap("2024-01-31", "2024-02-01", "2024-02-10", "2024-02-10")
    assert not factor_snapshot_is_visible("2024-01-31", snap, "2024-02-05")
    assert factor_snapshot_is_visible("2024-01-31", snap, "2024-02-10")


def test_panel_key_must_equal_valuation_date() -> None:
    snap = _snap("2024-01-15", "2024-01-16", "2024-01-17", "2024-01-17")
    assert not factor_snapshot_is_visible("2024-01-31", snap, "2024-12-31")


def test_missing_fields_bad_dates_bad_chronology_fail_closed() -> None:
    as_of = "2024-06-30"
    assert not factor_snapshot_is_visible("2024-01-31", None, as_of)
    assert not factor_snapshot_is_visible("2024-01-31", {}, as_of)
    assert not factor_snapshot_is_visible(
        "2024-01-31",
        {"valuation_date": "2024-01-31", "publication_date": "2024-02-01"},
        as_of,
    )
    assert not factor_snapshot_is_visible(
        "2024-01-31",
        _snap("2024-01-31", "not-a-date", "2024-02-02", "2024-02-02"),
        as_of,
    )
    bad = _snap("2024-01-31", "2024-02-01", "2024-01-15", "2024-02-02")
    assert not factor_snapshot_is_visible("2024-01-31", bad, as_of)
    # NaT / missing computation
    nat_meta = _snap("2024-01-31", "2024-02-01", "2024-02-02", "2024-02-02")
    nat_meta["computation_date"] = "NaT"
    assert not factor_snapshot_is_visible("2024-01-31", nat_meta, as_of)


def test_naive_aware_mix_fail_closed_no_raise() -> None:
    snap = {
        "valuation_date": "2024-01-31",
        "publication_date": "2024-02-01",
        "available_date": "2024-02-02",
        "computation_date": "2024-02-02",
    }
    # as_of aware vs naive snapshot dates
    as_of_aware = pd.Timestamp("2024-06-30", tz="UTC")
    assert factor_snapshot_is_visible("2024-01-31", snap, as_of_aware) is False
    # mixed inside snapshot
    mixed = dict(snap)
    mixed["available_date"] = pd.Timestamp("2024-02-02", tz="UTC")
    assert factor_snapshot_is_visible("2024-01-31", mixed, "2024-06-30") is False


def test_resolve_snapshot_never_invents_from_panel_key() -> None:
    meta_source_only = {"source": "nav", "chronology_status": "not_established"}
    assert resolve_factor_snapshot_metadata(meta_source_only, "2024-01-31") is None
    assert resolve_factor_snapshot_metadata({"source": "nav"}, "2024-01-31") is None
    assert resolve_factor_snapshot_metadata(None, "2024-01-31") is None


# ── cache_weighted_scores ───────────────────────────────────────────────────


def test_future_extreme_snapshot_does_not_change_historical_score() -> None:
    cache = _make_cache(
        funds=["000001", "000002"],
        dates=["2024-01-31", "2024-03-31"],
        factors={
            "mom": {
                "2024-01-31": {"000001": 1.0, "000002": 2.0},
                "2024-03-31": {"000001": 999.0, "000002": 999.0},
            }
        },
        meta={
            "mom": {
                "source": "test",
                "chronology_status": "established",
                "snapshots": {
                    "2024-01-31": _snap(
                        "2024-01-31", "2024-02-01", "2024-02-02", "2024-02-02"
                    ),
                    "2024-03-31": _snap(
                        "2024-03-31", "2024-04-01", "2024-04-02", "2024-04-02"
                    ),
                },
            }
        },
    )
    data = _data_with_cache(cache)
    scores = data.cache_weighted_scores("2024-02-15", {"mom": 1.0})
    assert scores == {"000001": 1.0, "000002": 2.0}
    # Future panel key is still before a later as_of, but only if chronology allows.
    later = data.cache_weighted_scores("2024-04-02", {"mom": 1.0})
    assert later == {"000001": 999.0, "000002": 999.0}


def test_available_in_future_rejects_even_when_panel_key_le_as_of() -> None:
    cache = _make_cache(
        funds=["000001"],
        dates=["2024-01-31"],
        factors={"mom": {"2024-01-31": {"000001": 5.0}}},
        meta={
            "mom": {
                "source": "test",
                "snapshots": {
                    "2024-01-31": _snap(
                        "2024-01-31", "2024-02-01", "2024-02-20", "2024-02-20"
                    ),
                },
            }
        },
    )
    data = _data_with_cache(cache)
    assert data.cache_weighted_scores("2024-02-10", {"mom": 1.0}) is None
    assert data.cache_weighted_scores("2024-02-20", {"mom": 1.0}) == {"000001": 5.0}


def test_opaque_or_missing_metadata_returns_none() -> None:
    opaque = _make_cache(
        funds=["000001"],
        dates=["2024-01-31"],
        factors={"mom": {"2024-01-31": {"000001": 1.0}}},
        meta={"mom": {"source": "nav"}},  # old source-only metadata
    )
    data = _data_with_cache(opaque)
    assert data.cache_weighted_scores("2024-12-31", {"mom": 1.0}) is None

    not_est = _make_cache(
        funds=["000001"],
        dates=["2024-01-31"],
        factors={"mom": {"2024-01-31": {"000001": 1.0}}},
        meta={"mom": {"source": "nav", "chronology_status": "not_established"}},
    )
    assert _data_with_cache(not_est).cache_weighted_scores("2024-12-31", {"mom": 1.0}) is None

    bad_chrono = _make_cache(
        funds=["000001"],
        dates=["2024-01-31"],
        factors={"mom": {"2024-01-31": {"000001": 1.0}}},
        meta={
            "mom": {
                "snapshots": {
                    "2024-01-31": _snap(
                        "2024-01-31", "2024-02-10", "2024-02-01", "2024-02-10"
                    ),
                }
            }
        },
    )
    assert (
        _data_with_cache(bad_chrono).cache_weighted_scores("2024-12-31", {"mom": 1.0})
        is None
    )


def test_panel_key_valuation_mismatch_rejected() -> None:
    cache = _make_cache(
        funds=["000001"],
        dates=["2024-01-31"],
        factors={"mom": {"2024-01-31": {"000001": 3.0}}},
        meta={
            "mom": {
                "snapshots": {
                    "2024-01-31": _snap(
                        "2024-01-15", "2024-01-16", "2024-01-17", "2024-01-17"
                    ),
                }
            }
        },
    )
    assert _data_with_cache(cache).cache_weighted_scores("2024-12-31", {"mom": 1.0}) is None


def test_picks_latest_qualified_snapshot_only() -> None:
    cache = _make_cache(
        funds=["000001"],
        dates=["2024-01-31", "2024-02-29", "2024-03-31"],
        factors={
            "mom": {
                "2024-01-31": {"000001": 1.0},
                "2024-02-29": {"000001": 2.0},
                "2024-03-31": {"000001": 3.0},
            }
        },
        meta={
            "mom": {
                "snapshots": {
                    "2024-01-31": _snap(
                        "2024-01-31", "2024-02-01", "2024-02-02", "2024-02-02"
                    ),
                    "2024-02-29": _snap(
                        "2024-02-29", "2024-03-01", "2024-03-02", "2024-03-02"
                    ),
                    # available only after as_of → not qualified
                    "2024-03-31": _snap(
                        "2024-03-31", "2024-04-01", "2024-04-10", "2024-04-10"
                    ),
                }
            }
        },
    )
    scores = _data_with_cache(cache).cache_weighted_scores(
        "2024-03-15", {"mom": 1.0}
    )
    assert scores == {"000001": 2.0}


def test_any_requested_factor_unqualified_blocks_partial_score() -> None:
    cache = _make_cache(
        funds=["000001"],
        dates=["2024-01-31"],
        factors={
            "good": {"2024-01-31": {"000001": 1.0}},
            "bad": {"2024-01-31": {"000001": 100.0}},
        },
        meta={
            "good": {
                "snapshots": {
                    "2024-01-31": _snap(
                        "2024-01-31", "2024-02-01", "2024-02-02", "2024-02-02"
                    ),
                }
            },
            "bad": {"source": "nav"},  # opaque
        },
    )
    data = _data_with_cache(cache)
    assert data.cache_weighted_scores("2024-12-31", {"good": 0.5, "bad": 0.5}) is None
    # Only good factor requested → ok
    assert data.cache_weighted_scores("2024-12-31", {"good": 1.0}) == {"000001": 1.0}
    # Missing requested factor entirely
    assert data.cache_weighted_scores("2024-12-31", {"good": 1.0, "missing": 1.0}) is None



def test_per_code_requires_full_factor_intersection_no_half_weight() -> None:
    """A fund missing any requested factor must not receive a partial score."""
    cache = _make_cache(
        funds=["000001", "000002", "000003"],
        dates=["2024-01-31"],
        factors={
            "f1": {
                "2024-01-31": {
                    "000001": 1.0,
                    "000002": 2.0,
                    # 000003 missing from f1
                }
            },
            "f2": {
                "2024-01-31": {
                    "000001": 10.0,
                    # 000002 missing from f2 → would be half-weight if buggy
                    "000003": 30.0,
                }
            },
        },
        meta={
            "f1": {
                "snapshots": {
                    "2024-01-31": _snap(
                        "2024-01-31", "2024-02-01", "2024-02-02", "2024-02-02"
                    ),
                }
            },
            "f2": {
                "snapshots": {
                    "2024-01-31": _snap(
                        "2024-01-31", "2024-02-01", "2024-02-02", "2024-02-02"
                    ),
                }
            },
        },
    )
    data = _data_with_cache(cache)
    scores = data.cache_weighted_scores("2024-12-31", {"f1": 0.5, "f2": 0.5})
    # Only 000001 has both factors.
    assert scores is not None
    assert set(scores.keys()) == {"000001"}
    assert scores["000001"] == pytest.approx(1.0 * 0.5 + 10.0 * 0.5)
    # Explicit: incomplete codes must be absent (not half-weight 2.0*0.5 or 30*0.5).
    assert "000002" not in scores
    assert "000003" not in scores

    # Single-factor request still scores the funds present for that factor.
    only_f1 = data.cache_weighted_scores("2024-12-31", {"f1": 1.0})
    assert only_f1 == {"000001": 1.0, "000002": 2.0}



def _chrono_meta(*factor_names: str) -> dict[str, dict]:
    snap = _snap("2024-01-31", "2024-02-01", "2024-02-02", "2024-02-02")
    return {
        name: {"source": "test", "snapshots": {"2024-01-31": dict(snap)}}
        for name in factor_names
    }


class _FakeFactorCache:
    """Minimal cache surface for value-shape tests (get + metadata only)."""

    def __init__(
        self,
        panels: dict[str, dict[str, dict[str, object]]],
        meta: dict[str, dict],
    ) -> None:
        self._panels = panels
        self._meta = meta

    def get(self, factor_name: str) -> dict[str, dict[str, object]] | None:
        return self._panels.get(str(factor_name))

    def get_factor_metadata(self, factor_name: str) -> dict | None:
        key = str(factor_name)
        if key not in self._meta:
            return None
        return dict(self._meta[key])


def test_disjoint_factor_code_sets_return_none() -> None:
    cache = _make_cache(
        funds=["000001", "000002"],
        dates=["2024-01-31"],
        factors={
            "f1": {"2024-01-31": {"000001": 1.0}},
            "f2": {"2024-01-31": {"000002": 2.0}},
        },
        meta=_chrono_meta("f1", "f2"),
    )
    scores = _data_with_cache(cache).cache_weighted_scores(
        "2024-12-31", {"f1": 0.5, "f2": 0.5}
    )
    assert scores is None


def test_codes_filter_keeps_only_complete_requested_codes() -> None:
    cache = _make_cache(
        funds=["000001", "000002", "000003"],
        dates=["2024-01-31"],
        factors={
            "f1": {
                "2024-01-31": {
                    "000001": 1.0,
                    "000002": 2.0,
                    "000003": 3.0,
                }
            },
            "f2": {
                "2024-01-31": {
                    "000001": 10.0,
                    "000002": 20.0,
                    "000003": 30.0,
                }
            },
        },
        meta=_chrono_meta("f1", "f2"),
    )
    data = _data_with_cache(cache)
    scores = data.cache_weighted_scores(
        "2024-12-31",
        {"f1": 0.5, "f2": 0.5},
        codes={"000002", "000003"},
    )
    assert scores is not None
    assert set(scores.keys()) == {"000002", "000003"}
    assert scores["000002"] == pytest.approx(2.0 * 0.5 + 20.0 * 0.5)
    assert scores["000003"] == pytest.approx(3.0 * 0.5 + 30.0 * 0.5)
    assert "000001" not in scores


def test_non_finite_or_invalid_factor_values_never_score() -> None:
    # Real panel path: +inf / -inf / NaN (NaN already omitted by get(), still covered).
    cache = _make_cache(
        funds=["000001", "000002", "000003", "000004"],
        dates=["2024-01-31"],
        factors={
            "mom": {
                "2024-01-31": {
                    "000001": float("nan"),
                    "000002": float("inf"),
                    "000003": float("-inf"),
                    "000004": 4.0,
                }
            }
        },
        meta=_chrono_meta("mom"),
    )
    scores = _data_with_cache(cache).cache_weighted_scores(
        "2024-12-31", {"mom": 1.0}
    )
    assert scores == {"000004": 4.0}
    assert all(math.isfinite(v) for v in scores.values())

    # Illegal string values via fake panel surface.
    fake = _FakeFactorCache(
        panels={
            "mom": {
                "2024-01-31": {
                    "000001": "not-a-number",
                    "000002": "1.5",
                }
            }
        },
        meta=_chrono_meta("mom"),
    )
    fake_scores = BacktestData(factor_cache=fake).cache_weighted_scores(
        "2024-12-31", {"mom": 1.0}
    )
    assert fake_scores == {"000002": 1.5}


def test_one_code_non_finite_excluded_others_still_score() -> None:
    cache = _make_cache(
        funds=["000001", "000002"],
        dates=["2024-01-31"],
        factors={
            "f1": {
                "2024-01-31": {
                    "000001": float("inf"),
                    "000002": 2.0,
                }
            },
            "f2": {
                "2024-01-31": {
                    "000001": 10.0,
                    "000002": 20.0,
                }
            },
        },
        meta=_chrono_meta("f1", "f2"),
    )
    scores = _data_with_cache(cache).cache_weighted_scores(
        "2024-12-31", {"f1": 0.5, "f2": 0.5}
    )
    assert scores is not None
    assert set(scores.keys()) == {"000002"}
    assert scores["000002"] == pytest.approx(2.0 * 0.5 + 20.0 * 0.5)
    assert "000001" not in scores
    assert all(math.isfinite(v) for v in scores.values())


def test_non_finite_factor_weight_returns_none() -> None:
    cache = _make_cache(
        funds=["000001"],
        dates=["2024-01-31"],
        factors={"mom": {"2024-01-31": {"000001": 1.0}}},
        meta=_chrono_meta("mom"),
    )
    data = _data_with_cache(cache)
    assert data.cache_weighted_scores("2024-12-31", {"mom": float("nan")}) is None
    assert data.cache_weighted_scores("2024-12-31", {"mom": float("inf")}) is None
    assert data.cache_weighted_scores("2024-12-31", {"mom": float("-inf")}) is None
    assert data.cache_weighted_scores("2024-12-31", {"mom": "bad"}) is None  # type: ignore[dict-item]
    # Mixed finite + non-finite weight among requested factors → whole None.
    cache2 = _make_cache(
        funds=["000001"],
        dates=["2024-01-31"],
        factors={
            "f1": {"2024-01-31": {"000001": 1.0}},
            "f2": {"2024-01-31": {"000001": 2.0}},
        },
        meta=_chrono_meta("f1", "f2"),
    )
    assert (
        _data_with_cache(cache2).cache_weighted_scores(
            "2024-12-31", {"f1": 1.0, "f2": float("inf")}
        )
        is None
    )


def test_all_returned_scores_are_finite() -> None:
    cache = _make_cache(
        funds=["000001", "000002"],
        dates=["2024-01-31"],
        factors={
            "f1": {"2024-01-31": {"000001": 1.25, "000002": -3.5}},
            "f2": {"2024-01-31": {"000001": 2.0, "000002": 0.5}},
        },
        meta=_chrono_meta("f1", "f2"),
    )
    scores = _data_with_cache(cache).cache_weighted_scores(
        "2024-12-31", {"f1": 0.4, "f2": 0.6}
    )
    assert scores is not None
    assert set(scores.keys()) == {"000001", "000002"}
    for code, score in scores.items():
        assert isinstance(score, float)
        assert math.isfinite(score), f"{code} score not finite: {score!r}"
    assert scores["000001"] == pytest.approx(1.25 * 0.4 + 2.0 * 0.6)
    assert scores["000002"] == pytest.approx(-3.5 * 0.4 + 0.5 * 0.6)


def test_as_of_none_or_illegal_does_not_use_cache_values() -> None:
    cache = _make_cache(
        funds=["000001"],
        dates=["2024-01-31"],
        factors={"mom": {"2024-01-31": {"000001": 7.0}}},
        meta={
            "mom": {
                "snapshots": {
                    "2024-01-31": _snap(
                        "2024-01-31", "2024-02-01", "2024-02-02", "2024-02-02"
                    ),
                }
            }
        },
    )
    data = _data_with_cache(cache)
    assert data.cache_weighted_scores(None, {"mom": 1.0}) is None
    assert data.cache_weighted_scores("not-a-date", {"mom": 1.0}) is None
    assert data.cache_weighted_scores(pd.NaT, {"mom": 1.0}) is None


# ── select_by_factor fallback ───────────────────────────────────────────────


def test_select_by_factor_opaque_cache_uses_realtime_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opaque = _make_cache(
        funds=["000001"],
        dates=["2024-01-31"],
        factors={"mom": {"2024-01-31": {"000001": 99.0}}},
        meta={"mom": {"source": "nav"}},
    )
    data = _data_with_cache(opaque)
    data.universe = {"000001": "测试基金A", "000002": "测试基金B"}

    calls: list[object] = []

    def fake_nav(
        data_obj: BacktestData,
        universe: dict[str, str],
        as_of: str | None,
        factor_weights: dict[str, float],
    ) -> dict[str, float]:
        calls.append(as_of)
        return {"000001": 1.5, "000002": 0.5}

    monkeypatch.setattr("core.backtest.select._select_from_nav", fake_nav)
    out = select_by_factor(
        data,
        factor_weights={"mom": 1.0},
        top_k=1,
        as_of="2024-02-15",
    )
    assert calls == ["2024-02-15"]
    assert len(out) == 1
    assert out[0].code == "000001"
    assert out[0].match_method == "factor"


def test_select_by_factor_as_of_none_skips_cache_sentinel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cache = _make_cache(
        funds=["000001"],
        dates=["2024-01-31"],
        factors={"mom": {"2024-01-31": {"000001": 50.0}}},
        meta={
            "mom": {
                "snapshots": {
                    "2024-01-31": _snap(
                        "2024-01-31", "2024-02-01", "2024-02-02", "2024-02-02"
                    ),
                }
            }
        },
    )
    data = _data_with_cache(cache)
    data.universe = {"000001": "基金甲"}

    seen: list[object] = []

    def fake_nav(
        data_obj: BacktestData,
        universe: dict[str, str],
        as_of: str | None,
        factor_weights: dict[str, float],
    ) -> dict[str, float]:
        seen.append(as_of)
        return {"000001": 1.0}

    monkeypatch.setattr("core.backtest.select._select_from_nav", fake_nav)
    # Must not invent 9999-12-31 for cache; falls back to NAV path.
    out = select_by_factor(data, factor_weights={"mom": 1.0}, top_k=1, as_of=None)
    assert seen == [None]
    assert len(out) == 1
    assert out[0].code == "000001"


# ── metadata index round-trip + get/get_all regression ──────────────────────


def test_metadata_index_json_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import core.factor_cache as fc

    cache_dir = tmp_path / "factor_cache"
    cache_dir.mkdir()
    monkeypatch.setattr(fc, "CACHE_DIR", cache_dir)
    monkeypatch.setattr(fc, "INDEX_PATH", cache_dir / "_index.json")

    cache = _make_cache(
        funds=["000001"],
        dates=["2024-01-31"],
        factors={"mom": {"2024-01-31": {"000001": 1.25}}},
        meta={
            "mom": {
                "source": "test",
                "chronology_status": "established",
                "snapshots": {
                    "2024-01-31": _snap(
                        "2024-01-31", "2024-02-01", "2024-02-02", "2024-02-02"
                    ),
                },
            }
        },
    )
    cache.save()

    loaded = FactorPanelCache()
    assert loaded.load() is True
    meta = loaded.get_factor_metadata("mom")
    assert meta is not None
    assert meta["chronology_status"] == "established"
    assert meta["snapshots"]["2024-01-31"]["available_date"] == "2024-02-02"
    # Mutating returned meta must not rewrite internal index
    meta["snapshots"]["2024-01-31"]["available_date"] = "2099-01-01"
    meta2 = loaded.get_factor_metadata("mom")
    assert meta2 is not None
    assert meta2["snapshots"]["2024-01-31"]["available_date"] == "2024-02-02"

    index = json.loads((cache_dir / "_index.json").read_text(encoding="utf-8"))
    assert "snapshots" in index["factors"]["mom"]
    assert index["factors"]["mom"]["snapshots"]["2024-01-31"]["valuation_date"] == (
        "2024-01-31"
    )


def test_old_cache_get_and_get_all_not_regressed() -> None:
    cache = _make_cache(
        funds=["000001", "000002"],
        dates=["2024-01-31", "2024-02-29"],
        factors={
            "mom": {
                "2024-01-31": {"000001": 1.0, "000002": 2.0},
                "2024-02-29": {"000001": 3.0},
            }
        },
        meta={"mom": {"source": "nav"}},  # legacy source-only
    )
    panel = cache.get("mom")
    assert panel is not None
    assert panel["2024-01-31"]["000001"] == 1.0
    assert panel["2024-02-29"]["000001"] == 3.0
    all_panels = cache.get_all()
    assert "mom" in all_panels
    assert all_panels["mom"]["2024-01-31"]["000002"] == 2.0
    # Research accessor still exposes coarse metadata
    assert cache.get_factor_metadata("mom") == {"source": "nav"}
    assert cache.get_factor_metadata("nope") is None
