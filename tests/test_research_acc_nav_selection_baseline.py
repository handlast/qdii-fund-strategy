"""Tests for degraded acc_nav_research_only monthly selection baseline."""

from __future__ import annotations

import csv
import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from scripts import research_acc_nav_selection_baseline as baseline


def _write_csv(path: Path, fields: list[str], rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _nav_rows(
    start: str = "2024-01-02",
    periods: int = 600,
    start_nav: float = 1.0,
    drift: float = 0.0005,
    seed: int = 0,
) -> list[dict[str, object]]:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range(start, periods=periods)
    nav = start_nav
    rows: list[dict[str, object]] = []
    for dt in dates:
        nav = max(0.01, nav * (1.0 + drift + float(rng.normal(0, 0.002))))
        unit = nav * 0.99
        rows.append(
            {
                "date": dt.strftime("%Y-%m-%d"),
                "nav": f"{unit:.6f}",
                "unit_nav": f"{unit:.6f}",
                "acc_nav": f"{nav:.6f}",
                "daily_return_pct": "0.0",
            }
        )
    return rows


def _unit_only_rows(start: str = "2024-01-02", periods: int = 400) -> list[dict[str, object]]:
    dates = pd.bdate_range(start, periods=periods)
    rows: list[dict[str, object]] = []
    nav = 1.0
    for dt in dates:
        nav *= 1.0003
        rows.append(
            {
                "date": dt.strftime("%Y-%m-%d"),
                "nav": f"{nav:.6f}",
                "unit_nav": f"{nav:.6f}",
            }
        )
    return rows


def _manifest_row(code: str, path: Path, sha256: str, **overrides: object) -> dict[str, object]:
    # Use absolute path so fixture is bound exactly as declared.
    row: dict[str, object] = {
        "code": code,
        "path": str(path.resolve()),
        "rows": "100",
        "start_date": "2024-01-01",
        "end_date": "2026-06-30",
        "columns": "date|nav|unit_nav|acc_nav",
        "has_unit_nav": "true",
        "has_acc_nav": "true",
        "has_adjusted_nav": "false",
        "nav_eq_unit_nav": "true",
        "acc_nav_complete_positive": "true",
        "adjusted_nav_complete_positive": "false",
        "nav_basis_used": "acc_nav",
        "return_basis_candidate": "acc_nav_research_only",
        "return_basis": "acc_nav_research_only",
        "research_only": "true",
        "production_allowed": "false",
        "degraded": "true",
        "degraded_reason": "missing_adjusted_nav",
        "date_unique": "true",
        "date_monotonic": "true",
        "sha256": sha256,
        "generated_from_commit": "x",
    }
    row.update(overrides)
    return row


def _eligibility_ok() -> dict[str, object]:
    return {
        "status": "RESEARCH_BACKTEST_ELIGIBLE",
        "eligible_for_research_backtest": True,
        "eligible_for_production_backtest": False,
        "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
        "factor_mining_allowed": False,
        "optimization_allowed": False,
        "shadow_allowed": False,
        "production_allowed": False,
        "gate_unlock": False,
        "adjusted_nav_complete_count": 0,
        "acc_nav_complete_count": 2,
    }


def _write_fund_nav(path: Path, **kwargs: object) -> str:
    rows = _nav_rows(**kwargs)  # type: ignore[arg-type]
    _write_csv(
        path,
        ["date", "nav", "unit_nav", "acc_nav", "daily_return_pct"],
        rows,
    )
    return _sha256_file(path)


def _write_two_fund_fixture(tmp_path: Path) -> dict[str, Path]:
    nav_dir = tmp_path / "nav"
    nav_dir.mkdir()
    paths = {
        "nav_dir": nav_dir,
        "manifest": tmp_path / "manifest.csv",
        "012922": nav_dir / "012922.csv",
        "021842": nav_dir / "021842.csv",
        "017641": nav_dir / "017641.csv",
    }
    sha_a = _write_fund_nav(paths["012922"], seed=1, drift=0.0008)
    sha_b = _write_fund_nav(paths["021842"], seed=2, drift=0.0003)
    sha_c = _write_fund_nav(paths["017641"], seed=3, drift=0.0001)
    rows = [
        _manifest_row("012922", paths["012922"], sha_a),
        _manifest_row("021842", paths["021842"], sha_b),
        _manifest_row("017641", paths["017641"], sha_c),
    ]
    _write_csv(paths["manifest"], list(rows[0].keys()), rows)
    return paths


def test_default_universe_excludes_control() -> None:
    assert baseline.resolve_fund_universe() == ["012922", "021842"]
    assert "017641" not in baseline.resolve_fund_universe()


def test_control_requires_explicit_opt_in() -> None:
    assert baseline.resolve_fund_universe(include_control=True) == [
        "012922",
        "021842",
        "017641",
    ]


def test_fourth_fund_rejected() -> None:
    with pytest.raises(baseline.ResearchBaselineError, match="outside fixed research contract"):
        baseline.assert_allowed_fund_universe(
            ["012922", "021842", "999999"],
            include_control=False,
        )


def test_synthetic_visibility_lag_is_two_business_days() -> None:
    as_of = pd.Timestamp("2025-01-31")
    cutoff = baseline.apply_synthetic_visibility_lag(as_of, 2)
    assert cutoff == pd.Timestamp("2025-01-29")
    assert cutoff < as_of
    with pytest.raises(baseline.ResearchBaselineError, match="fixed"):
        baseline.apply_synthetic_visibility_lag(as_of, 1)


def test_score_cutoff_never_uses_post_decision_data() -> None:
    dates = pd.bdate_range("2024-01-02", periods=300)
    values = np.linspace(1.0, 1.2, len(dates))
    series = pd.Series(values, index=dates)
    decision_as_of = pd.Timestamp("2024-12-31")
    score_cutoff = baseline.apply_synthetic_visibility_lag(decision_as_of, 2)
    post = series.index > score_cutoff
    series.loc[post] = series.loc[post] * 10.0
    scores_blocked = baseline.score_funds_as_of({"A": series}, ["A"], score_cutoff)
    visible_only = series[series.index <= score_cutoff].copy()
    scores_visible = baseline.score_funds_as_of({"A": visible_only}, ["A"], score_cutoff)
    assert scores_blocked and scores_visible
    assert math.isclose(scores_blocked["A"], scores_visible["A"], rel_tol=1e-12)


def test_unit_nav_only_fails_closed(tmp_path: Path) -> None:
    nav_a = tmp_path / "012922.csv"
    nav_b = tmp_path / "021842.csv"
    _write_csv(nav_a, ["date", "nav", "unit_nav"], _unit_only_rows())
    sha_b = _write_fund_nav(nav_b, seed=2)
    sha_a = _sha256_file(nav_a)
    manifest = tmp_path / "manifest.csv"
    rows = [
        _manifest_row("012922", nav_a, sha_a),
        _manifest_row("021842", nav_b, sha_b),
    ]
    _write_csv(manifest, list(rows[0].keys()), rows)
    with pytest.raises(baseline.ResearchBaselineError, match="unit-nav-only|missing acc_nav|NAV basis"):
        baseline.load_scoped_acc_nav_universe(
            ["012922", "021842"],
            manifest_path=manifest,
            gate_snapshot={
                "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
                "gate_unlock": False,
                "production_allowed": False,
            },
            include_control=False,
        )


def test_missing_manifest_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(baseline.ResearchBaselineError, match="manifest file not found"):
        baseline.load_manifest_rows(tmp_path / "missing.csv")


def test_illegal_manifest_production_allowed_fails_closed() -> None:
    with pytest.raises(baseline.ResearchBaselineError, match="production_allowed"):
        baseline.validate_manifest_row(
            "012922",
            {
                "has_acc_nav": "true",
                "research_only": "true",
                "production_allowed": "true",
                "return_basis": "acc_nav_research_only",
                "path": "x.csv",
                "sha256": "a" * 64,
            },
        )


def test_illegal_manifest_wrong_basis_fails_closed() -> None:
    with pytest.raises(baseline.ResearchBaselineError, match="return_basis"):
        baseline.validate_manifest_row(
            "012922",
            {
                "has_acc_nav": "true",
                "research_only": "true",
                "production_allowed": "false",
                "return_basis": "unit_nav_unadjusted_research_only",
                "path": "x.csv",
                "sha256": "a" * 64,
            },
        )


def test_missing_or_illegal_sha256_fails_closed() -> None:
    with pytest.raises(baseline.ResearchBaselineError, match="sha256"):
        baseline.validate_manifest_row(
            "012922",
            {
                "has_acc_nav": "true",
                "research_only": "true",
                "production_allowed": "false",
                "return_basis": "acc_nav_research_only",
                "path": "x.csv",
                "sha256": "not-a-hash",
            },
        )


def test_acc_nav_basis_selected(tmp_path: Path) -> None:
    paths = _write_two_fund_fixture(tmp_path)
    loaded = baseline.load_scoped_acc_nav_universe(
        ["012922", "021842"],
        manifest_path=paths["manifest"],
        gate_snapshot={
            "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
            "gate_unlock": False,
            "production_allowed": False,
        },
        include_control=False,
    )
    assert set(loaded) == {"012922", "021842"}
    for item in loaded.values():
        assert item.series.attrs["return_basis"] == "acc_nav_research_only"
        assert item.series.attrs["selected_column"] == "acc_nav"
        assert item.sha256 == _sha256_file(item.path)


def test_output_metadata_and_permissions(tmp_path: Path) -> None:
    paths = _write_two_fund_fixture(tmp_path)
    summary = _eligibility_ok()
    result = baseline.run_acc_nav_selection_baseline(
        manifest_path=paths["manifest"],
        eligibility_summary=summary,
    )
    assert result["title"].startswith("DEGRADED RESEARCH ONLY")
    assert result["return_basis"] == "acc_nav_research_only"
    assert result["synthetic_visibility_lag_business_days"] == 2
    assert result["real_first_visible_datetime_established"] is False
    assert result["backtest_credibility"] == "blocked"
    assert result["research_only"] is True
    assert result["production_allowed"] is False
    assert result["production_allowed"] is summary["production_allowed"]
    assert result["gate_unlock"] is False
    assert result["gate_unlock"] is summary["gate_unlock"]
    assert result["source_approval_status"] == "not_approved"
    assert result["factor_mining_allowed"] is False
    assert result["factor_mining_allowed"] is summary["factor_mining_allowed"]
    assert result["optimization_allowed"] is False
    assert result["optimization_allowed"] is summary["optimization_allowed"]
    assert result["shadow_allowed"] is False
    assert result["shadow_allowed"] is summary["shadow_allowed"]
    assert result["eligible_for_production_backtest"] is False
    assert (
        result["eligible_for_production_backtest"]
        is summary["eligible_for_production_backtest"]
    )
    assert result["limited_two_fund_pilot"] is True
    assert result["funds"] == ["012922", "021842"]
    text = baseline.format_table(result)
    assert "DEGRADED RESEARCH ONLY" in text
    for banned in ("有效", "有选基能力", "推荐", "最优", "可实盘"):
        assert banned not in text
        assert banned not in json.dumps(result, ensure_ascii=False)


def test_default_run_does_not_write_data_or_results(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths = _write_two_fund_fixture(tmp_path)
    data_dir = tmp_path / "data"
    results_dir = tmp_path / "results"
    data_dir.mkdir()
    results_dir.mkdir()
    before_data = {p.relative_to(data_dir) for p in data_dir.rglob("*")}
    before_results = {p.relative_to(results_dir) for p in results_dir.rglob("*")}
    monkeypatch.chdir(tmp_path)
    result = baseline.run_acc_nav_selection_baseline(
        manifest_path=paths["manifest"],
        eligibility_summary=_eligibility_ok(),
    )
    assert result["decision_month_count"] == 17
    after_data = {p.relative_to(data_dir) for p in data_dir.rglob("*")}
    after_results = {p.relative_to(results_dir) for p in results_dir.rglob("*")}
    assert after_data == before_data
    assert after_results == before_results


def test_non_finite_returns_excluded_from_results() -> None:
    scores = {"A": 1.0, "B": float("nan"), "C": float("inf"), "D": 0.5}
    selected = baseline.select_top_k(scores, top_k=1)
    assert selected == ["A"]
    equal_ok = baseline.equal_weight_return({"A": 0.1, "B": float("nan")})
    assert equal_ok is not None
    assert math.isclose(equal_ok, 0.1)
    assert baseline.equal_weight_return({"A": float("inf")}) is None


def test_eligibility_gate_open_rejected() -> None:
    bad = _eligibility_ok()
    bad["gate_status"] = "GATE_OPEN"
    with pytest.raises(baseline.ResearchBaselineError, match="gate_status"):
        baseline.require_research_eligibility(bad)


def test_eligibility_permission_true_rejected() -> None:
    bad = _eligibility_ok()
    bad["factor_mining_allowed"] = True
    with pytest.raises(baseline.ResearchBaselineError, match="factor_mining_allowed"):
        baseline.require_research_eligibility(bad)


def test_eligibility_string_bool_rejected() -> None:
    bad = _eligibility_ok()
    bad["eligible_for_research_backtest"] = "true"
    with pytest.raises(baseline.ResearchBaselineError, match="boolean True"):
        baseline.require_research_eligibility(bad)


def test_eligibility_missing_field_rejected() -> None:
    bad = _eligibility_ok()
    del bad["shadow_allowed"]
    with pytest.raises(baseline.ResearchBaselineError, match="missing required field"):
        baseline.require_research_eligibility(bad)


def test_eligibility_does_not_overwrite_unsafe_fields() -> None:
    # Probe: if somehow unsafe fields are present, function must reject, not sanitize.
    bad = _eligibility_ok()
    bad["gate_status"] = "GATE_OPEN"
    bad["optimization_allowed"] = True
    with pytest.raises(baseline.ResearchBaselineError):
        baseline.require_research_eligibility(bad)


def test_eligibility_gate_unlock_missing_rejected() -> None:
    bad = _eligibility_ok()
    del bad["gate_unlock"]
    with pytest.raises(baseline.ResearchBaselineError, match="missing required field"):
        baseline.require_research_eligibility(bad)


def test_eligibility_gate_unlock_true_rejected() -> None:
    bad = _eligibility_ok()
    bad["gate_unlock"] = True
    with pytest.raises(baseline.ResearchBaselineError, match="gate_unlock"):
        baseline.require_research_eligibility(bad)


def test_eligibility_gate_unlock_string_false_rejected() -> None:
    bad = _eligibility_ok()
    bad["gate_unlock"] = "false"
    with pytest.raises(baseline.ResearchBaselineError, match="boolean False"):
        baseline.require_research_eligibility(bad)


def test_eligibility_gate_unlock_int_zero_rejected() -> None:
    bad = _eligibility_ok()
    bad["gate_unlock"] = 0
    with pytest.raises(baseline.ResearchBaselineError, match="boolean False"):
        baseline.require_research_eligibility(bad)


def test_default_builder_adapter_supplies_gate_unlock() -> None:
    """Checker-like builder may omit gate_unlock; adapter must fill False only when missing."""

    def builder() -> dict[str, object]:
        raw = _eligibility_ok()
        del raw["gate_unlock"]
        return raw

    verified = baseline.require_research_eligibility(summary_builder=builder)
    assert verified["gate_unlock"] is False
    assert "gate_unlock" in verified


def test_builder_does_not_overwrite_existing_gate_unlock() -> None:
    """Adapter must not sanitize unsafe gate_unlock from builder output."""

    def builder_true() -> dict[str, object]:
        raw = _eligibility_ok()
        raw["gate_unlock"] = True
        return raw

    with pytest.raises(baseline.ResearchBaselineError, match="gate_unlock"):
        baseline.require_research_eligibility(summary_builder=builder_true)

    def builder_zero() -> dict[str, object]:
        raw = _eligibility_ok()
        raw["gate_unlock"] = 0
        return raw

    with pytest.raises(baseline.ResearchBaselineError, match="boolean False"):
        baseline.require_research_eligibility(summary_builder=builder_zero)


def test_gate_unlock_output_uses_verified_summary_value(tmp_path: Path) -> None:
    paths = _write_two_fund_fixture(tmp_path)
    summary = _eligibility_ok()
    result = baseline.run_acc_nav_selection_baseline(
        manifest_path=paths["manifest"],
        eligibility_summary=summary,
    )
    assert result["gate_unlock"] is False
    assert result["gate_unlock"] is summary["gate_unlock"]


def test_include_control_adds_017641(tmp_path: Path) -> None:
    paths = _write_two_fund_fixture(tmp_path)
    result = baseline.run_acc_nav_selection_baseline(
        include_control=True,
        manifest_path=paths["manifest"],
        eligibility_summary=_eligibility_ok(),
    )
    assert result["funds"] == ["012922", "021842", "017641"]
    assert result["limited_two_fund_pilot"] is False


def test_cli_rejects_open_parameter_surface() -> None:
    parser = baseline.build_parser()
    option_strings = {opt for action in parser._actions for opt in action.option_strings}
    for banned in (
        "--funds",
        "--start",
        "--final-decision-month",
        "--top-k",
        "--cost-bps",
        "--optimize",
        "--grid",
        "--random-trials",
        "--production",
        "--write-results",
        "--nav-dir",
    ):
        assert banned not in option_strings
    assert "--include-control" in option_strings
    assert "--json" in option_strings


def test_non_default_internal_params_rejected(tmp_path: Path) -> None:
    paths = _write_two_fund_fixture(tmp_path)
    with pytest.raises(baseline.ResearchBaselineError, match="top_k is fixed"):
        baseline.run_acc_nav_selection_baseline(
            top_k=2,
            manifest_path=paths["manifest"],
            eligibility_summary=_eligibility_ok(),
        )
    with pytest.raises(baseline.ResearchBaselineError, match="cost_bps is fixed"):
        baseline.run_acc_nav_selection_baseline(
            cost_bps=10,
            manifest_path=paths["manifest"],
            eligibility_summary=_eligibility_ok(),
        )
    with pytest.raises(baseline.ResearchBaselineError, match="date range is fixed"):
        baseline.run_acc_nav_selection_baseline(
            start="2024-01-01",
            manifest_path=paths["manifest"],
            eligibility_summary=_eligibility_ok(),
        )


def test_missing_score_skips_entire_month(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    paths = _write_two_fund_fixture(tmp_path)
    real_score = baseline.score_funds_as_of

    def _partial(nav_cache, codes, score_cutoff):  # type: ignore[no-untyped-def]
        scores = real_score(nav_cache, codes, score_cutoff)
        scores.pop("021842", None)
        return scores

    monkeypatch.setattr(baseline, "score_funds_as_of", _partial)
    result = baseline.run_acc_nav_selection_baseline(
        manifest_path=paths["manifest"],
        eligibility_summary=_eligibility_ok(),
    )
    assert result["effective_month_count"] == 0
    assert result["monthly"] == []
    assert any(item["reason"] == "missing_score_codes" for item in result["empty_month_reasons"])
    assert any(
        "021842" in (item.get("missing_score_codes") or [])
        for item in result["empty_month_reasons"]
    )


def test_missing_month_return_skips_entire_month(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths = _write_two_fund_fixture(tmp_path)
    real_ret = baseline.monthly_return_proxy

    def _partial(nav, year, month):  # type: ignore[no-untyped-def]
        # Drop first fund monthly return always.
        code = nav.attrs.get("code")
        if code == "012922":
            return None
        return real_ret(nav, year, month)

    monkeypatch.setattr(baseline, "monthly_return_proxy", _partial)
    result = baseline.run_acc_nav_selection_baseline(
        manifest_path=paths["manifest"],
        eligibility_summary=_eligibility_ok(),
    )
    assert result["effective_month_count"] == 0
    assert any(
        item["reason"] == "missing_month_return_codes" for item in result["empty_month_reasons"]
    )


def test_checksum_mismatch_fails_closed(tmp_path: Path) -> None:
    paths = _write_two_fund_fixture(tmp_path)
    # Corrupt one sha in manifest.
    rows = list(csv.DictReader(paths["manifest"].open(encoding="utf-8")))
    for row in rows:
        if row["code"] == "012922":
            row["sha256"] = "0" * 64
    _write_csv(paths["manifest"], list(rows[0].keys()), rows)
    with pytest.raises(baseline.ResearchBaselineError, match="sha256 mismatch"):
        baseline.load_scoped_acc_nav_universe(
            ["012922", "021842"],
            manifest_path=paths["manifest"],
            gate_snapshot={
                "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
                "gate_unlock": False,
                "production_allowed": False,
            },
            include_control=False,
        )


def test_declared_path_missing_fails_closed_no_fallback(tmp_path: Path) -> None:
    paths = _write_two_fund_fixture(tmp_path)
    # Point 012922 to a non-existent declared path while real file exists under nav_dir.
    rows = list(csv.DictReader(paths["manifest"].open(encoding="utf-8")))
    for row in rows:
        if row["code"] == "012922":
            row["path"] = str((tmp_path / "missing" / "012922.csv").resolve())
    _write_csv(paths["manifest"], list(rows[0].keys()), rows)
    with pytest.raises(baseline.ResearchBaselineError, match="does not exist"):
        baseline.load_scoped_acc_nav_universe(
            ["012922", "021842"],
            manifest_path=paths["manifest"],
            gate_snapshot={
                "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
                "gate_unlock": False,
                "production_allowed": False,
            },
            include_control=False,
        )


def test_monthly_rows_record_lag_and_basis(tmp_path: Path) -> None:
    paths = _write_two_fund_fixture(tmp_path)
    result = baseline.run_acc_nav_selection_baseline(
        manifest_path=paths["manifest"],
        eligibility_summary=_eligibility_ok(),
    )
    assert result["decision_month_count"] == 17
    for row in result["monthly"]:
        assert row["return_basis"] == "acc_nav_research_only"
        assert row["scoped_funds"] == ["012922", "021842"]
        assert set(row["scores"]) == {"012922", "021842"}
        assert set(row["universe_month_returns"]) == {"012922", "021842"}
        decision_as_of = pd.Timestamp(row["decision_as_of"])
        score_cutoff = pd.Timestamp(row["score_cutoff"])
        assert score_cutoff == baseline.apply_synthetic_visibility_lag(decision_as_of, 2)
        assert score_cutoff < decision_as_of
