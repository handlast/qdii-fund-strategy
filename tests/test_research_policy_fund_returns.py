from __future__ import annotations

import pandas as pd
import pytest

from scripts.research_policy_fund_returns import (
    PolicyFundReturnError,
    _build_benchmark,
    _direction_conflict_horizons,
    _resolve_persisted_nav_paths,
    _forward_window,
    _return_between,
    load_nav_series,
)


def test_nav_loader_never_falls_back_from_missing_nav_column(tmp_path) -> None:
    path = tmp_path / "000001.csv"
    pd.DataFrame(
        {
            "date": ["2023-01-03", "2023-01-04"],
            "unit_nav": [1.0, 1.1],
        }
    ).to_csv(path, index=False)

    with pytest.raises(PolicyFundReturnError, match="date/nav"):
        load_nav_series(tmp_path, ["000001"])


def test_benchmark_uses_available_member_floor_and_strict_forward_window() -> None:
    dates = pd.date_range("2023-01-03", periods=4, freq="B")
    nav = {
        f"00000{index}": pd.Series(1.0 + 0.01 * index * dates.dayofyear / 365, index=dates)
        for index in range(1, 6)
    }
    benchmark, members = _build_benchmark(nav)

    assert int(members.loc[dates[1]]) == 5
    window = _forward_window(nav["000001"], dates[0], 1)
    assert window is not None
    assert window[0] == dates[1]
    assert _return_between(benchmark, window[0], window[1]) is not None


def test_explicit_factor_panel_does_not_use_default_dataset_nav(monkeypatch, tmp_path) -> None:
    import scripts.research_policy_fund_returns as module

    def fail_if_resolved(*args, **kwargs):
        raise AssertionError("explicit factor panel must use the explicit NAV directory")

    monkeypatch.setattr(module, "latest_view_paths", fail_if_resolved)
    assert _resolve_persisted_nav_paths(
        tmp_path,
        dataset_id="default-dataset",
        fund_codes=["000001"],
        use_persisted=False,
        offline=False,
    ) == {}


def test_fund_return_output_lineage_includes_thresholds(tmp_path) -> None:
    from scripts.research_policy_fund_returns import _default_output_dir

    base = tmp_path / "policy_fund_return_research_base"
    base.mkdir()
    hashes = {"factor_panel": "1" * 64, "nav_files": {"000001": "2" * 64}}
    (base / "manifest.json").write_text(
        __import__("json").dumps(
            {
                "inputs": {
                    "factor_panel": {"sha256": hashes["factor_panel"]},
                    "nav_files": [{"code": "000001", "sha256": "2" * 64}],
                },
                "research_config": {"min_cross_section": 8, "min_periods": 12},
            }
        ),
        encoding="utf-8",
    )

    resolved = _default_output_dir(
        base,
        hashes,
        {"min_cross_section": 8, "min_periods": 6},
    )

    assert resolved != base
    assert resolved.name.startswith("policy_fund_return_research_base_")
    assert (
        _default_output_dir(
            base,
            hashes,
            {"min_cross_section": 8, "min_periods": 12},
        )
        == base
    )


def test_pooled_and_cross_section_direction_conflict_is_explicit() -> None:
    assert _direction_conflict_horizons(
        {1: {"pooled_spearman_excess": 0.2}},
        {1: {"mean_ic": -0.1}},
    ) == ["1"]
    assert _direction_conflict_horizons(
        {1: {"pooled_spearman_excess": 0.2}},
        {1: {"mean_ic": 0.1}},
    ) == []
