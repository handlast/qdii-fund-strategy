from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from scripts.research_mixed_factor_oos import (
    GlobalContext,
    ROOT,
    _assert_scratch,
    _combine_scores,
    _gp_raw_score,
)
from core.gp_parser import build_compute_fn


def test_combine_scores_requires_common_asof_dates() -> None:
    assert _combine_scores({"2025-01-01": 20.0, "2025-01-02": 30.0}, {"2025-01-01": 40.0}) == {
        "2025-01-01": 30.0
    }


def test_global_context_uses_latest_observation_not_future() -> None:
    context = GlobalContext(
        industry_dates=np.array(["2025-01-02"], dtype="datetime64[ns]"),
        industry_goodness=np.array([0.8]),
        policy_dates=np.array(["2025-01-01"], dtype="datetime64[ns]"),
        policy_goodness=np.array([0.5]),
        industry_file_count=1,
        policy_file_count=1,
        industry_source_sha256="industry",
        policy_source_sha256="policy",
    )
    assert context.lookup("2025-01-01")["components"] == ["policy_composite_score"]
    assert context.lookup("2025-01-03")["component_count"] == 2
    assert context.lookup("2024-12-31") is None


def test_gp_raw_score_excludes_signal_day() -> None:
    dates = pd.date_range("2025-01-01", periods=25, freq="D")
    nav = pd.Series(np.linspace(1.0, 2.0, len(dates)), index=dates)
    fn = build_compute_fn("log(abs(mom_1m))")
    before = _gp_raw_score(nav, dates[-1], fn)
    nav.iloc[-1] = 100.0
    after = _gp_raw_score(nav, dates[-1], fn)
    assert before == pytest.approx(after)


def test_research_output_guard_blocks_protected_roots() -> None:
    with pytest.raises(ValueError):
        _assert_scratch(ROOT / "data" / "results")
