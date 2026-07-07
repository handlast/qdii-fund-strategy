from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from scripts import backfill_acc_nav

MISSING_NAV_CODES = ["026207", "026247", "026292", "026439", "026647", "026704"]


def _coverage_row(
    code: str,
    *,
    in_universe: bool = True,
    has_nav_file: bool = True,
    nav_basis_used: str = "acc_nav",
    acc_complete: bool = True,
    degraded_reason: str = "missing_adjusted_nav",
) -> dict[str, object]:
    return {
        "code": code,
        "source": "nav_file+universe" if in_universe and has_nav_file else "universe",
        "rows": 3 if has_nav_file else 0,
        "date_start": "2026-01-01" if has_nav_file else "",
        "date_end": "2026-01-03" if has_nav_file else "",
        "has_unit_nav": has_nav_file,
        "has_acc_nav": acc_complete,
        "acc_nav_complete_positive": acc_complete,
        "has_adjusted_nav": False,
        "adjusted_nav_complete_positive": False,
        "nav_basis_used": nav_basis_used if has_nav_file else "",
        "return_basis": "acc_nav_research_only" if nav_basis_used == "acc_nav" else "unit_nav_unadjusted_research_only",
        "research_only": True,
        "production_allowed": False,
        "degraded": True,
        "degraded_reason": degraded_reason if has_nav_file else "missing_nav_file",
        "in_manifest": False,
        "has_nav_file": has_nav_file,
        "in_universe": in_universe,
        "fund_name": f"Fund {code}",
    }


def _coverage_rows() -> list[dict[str, object]]:
    rows = [
        _coverage_row("012922"),
        _coverage_row("021842"),
        _coverage_row("017641", in_universe=False),
    ]
    rows.extend(
        _coverage_row(code, has_nav_file=False, acc_complete=False)
        for code in MISSING_NAV_CODES
    )
    return rows


def _write_policy(path: Path, *, production_code: str = "") -> None:
    lines = [
        "code,fund_name,universe_status,status,approved_for_backfill_dry_run,"
        "approved_for_production,expected_nav_basis,reason",
        _policy_line("012922", "approved_acc_nav_pilot", True, "acc_nav", production_code=production_code),
        _policy_line("021842", "approved_acc_nav_pilot", True, "acc_nav", production_code=production_code),
        _policy_line("017641", "out_of_universe_candidate", False, "acc_nav", production_code=production_code),
    ]
    lines.extend(
        _policy_line(code, "universe_missing_nav", False, "missing_nav_file", production_code=production_code)
        for code in MISSING_NAV_CODES
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _policy_line(
    code: str,
    status: str,
    approved: bool,
    expected: str,
    *,
    production_code: str,
) -> str:
    production = "true" if code == production_code else "false"
    universe_status = "out_of_universe_observed" if status == "out_of_universe_candidate" else "frozen_universe"
    if status == "universe_missing_nav":
        universe_status = "frozen_universe_missing_nav"
    return (
        f"{code},Fund {code},{universe_status},{status},"
        f"{str(approved).lower()},{production},{expected},fixture"
    )


@pytest.fixture
def allowlist_policy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    policy = tmp_path / "allowlist.csv"
    _write_policy(policy)
    monkeypatch.setattr(backfill_acc_nav.guard.coverage, "build_coverage_rows", _coverage_rows)
    return policy


def _valid_nav() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": ["2026-01-01", "2026-01-02", "2026-01-03"],
            "nav": [1.0, 1.01, 1.02],
            "unit_nav": [1.0, 1.01, 1.02],
            "daily_return_pct": [0.0, 1.0, 0.99],
            "acc_nav": [1.0, 1.11, 1.12],
        }
    )


def _patch_fetch(monkeypatch: pytest.MonkeyPatch, df: pd.DataFrame, calls: list[str] | None = None) -> None:
    def fake_fetch(code: str) -> pd.DataFrame:
        if calls is not None:
            calls.append(code)
        return df.copy()

    monkeypatch.setattr(backfill_acc_nav, "fetch_fund_nav_from_akshare", fake_fetch)


def _patch_fetch_fail(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    def fail_if_called(code: str) -> pd.DataFrame:
        calls.append(code)
        raise AssertionError(f"fetch should not be called for {code}")

    monkeypatch.setattr(backfill_acc_nav, "fetch_fund_nav_from_akshare", fail_if_called)
    return calls


def test_main_requires_explicit_codes_before_fetch(
    allowlist_policy: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls = _patch_fetch_fail(monkeypatch)

    rc = backfill_acc_nav.main(["--allowlist-policy", str(allowlist_policy)])

    captured = capsys.readouterr()
    assert rc == 2
    assert "必须显式提供 --codes" in captured.err
    assert calls == []


def test_policy_only_without_codes_prints_summary_and_does_not_fetch_or_write(
    allowlist_policy: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls = _patch_fetch_fail(monkeypatch)

    rc = backfill_acc_nav.main(["--policy-only", "--allowlist-policy", str(allowlist_policy)])

    output = capsys.readouterr().out
    assert rc == 0
    assert "acc_nav backfill guard dry-run" in output
    assert "requested_codes: <none>" in output
    assert "writes: false" in output
    assert "network: false" in output
    assert "backfill_invoked: false" in output
    assert "status: PASS" in output
    assert calls == []
    assert not (tmp_path / "012922.csv").exists()


def test_policy_only_with_approved_codes_only_validates(
    allowlist_policy: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls = _patch_fetch_fail(monkeypatch)

    rc = backfill_acc_nav.main(
        [
            "--policy-only",
            "--codes",
            "012922,021842",
            "--allowlist-policy",
            str(allowlist_policy),
        ]
    )

    output = capsys.readouterr().out
    assert rc == 0
    assert "requested_codes: 012922,021842" in output
    assert "status: PASS" in output
    assert calls == []


@pytest.mark.parametrize("code", ["017641", *MISSING_NAV_CODES, "000001"])
def test_policy_only_blocks_candidate_missing_and_policy_external_codes(
    allowlist_policy: Path,
    code: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls = _patch_fetch_fail(monkeypatch)

    rc = backfill_acc_nav.main(
        ["--policy-only", "--codes", code, "--allowlist-policy", str(allowlist_policy)]
    )

    output = capsys.readouterr().out
    assert rc == 1
    assert code in output
    assert "status: FAIL" in output
    assert calls == []


@pytest.mark.parametrize("code", ["017641", *MISSING_NAV_CODES, "000001"])
def test_blocked_codes_fail_before_fetch(
    allowlist_policy: Path,
    tmp_path: Path,
    code: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _patch_fetch_fail(monkeypatch)

    with pytest.raises(backfill_acc_nav.BackfillPolicyError, match=code):
        backfill_acc_nav.run_backfill([code], nav_dir=tmp_path, allowlist_policy=allowlist_policy)

    assert calls == []


def test_dry_run_is_default_and_does_not_write(
    allowlist_policy: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    _patch_fetch(monkeypatch, _valid_nav(), calls)

    results = backfill_acc_nav.run_backfill(["012922"], nav_dir=tmp_path, allowlist_policy=allowlist_policy)

    assert len(results) == 1
    assert calls == ["012922"]
    result = results[0]
    assert result.fund_code == "012922"
    assert result.fetched_rows == 3
    assert result.existing_rows == 0
    assert result.latest_date == "2026-01-03"
    assert result.has_acc_nav is True
    assert result.would_write is True
    assert result.skip_reason == ""
    assert result.wrote is False
    assert not (tmp_path / "012922.csv").exists()


def test_write_mode_writes_valid_acc_nav_without_daily_return(
    allowlist_policy: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_fetch(monkeypatch, _valid_nav())

    result = backfill_acc_nav.run_backfill(
        "012922",
        write=True,
        nav_dir=tmp_path,
        allowlist_policy=allowlist_policy,
    )[0]

    assert result.wrote is True
    written = pd.read_csv(tmp_path / "012922.csv")
    assert list(written.columns) == ["date", "nav", "unit_nav", "daily_return_pct", "acc_nav"]
    assert "daily_return" not in written.columns
    assert "adjusted_nav" not in written.columns
    assert written["nav"].equals(written["unit_nav"])
    assert not written["acc_nav"].equals(written["unit_nav"])


@pytest.mark.parametrize(
    ("mutate", "reason"),
    [
        (lambda df: df.drop(columns=["unit_nav"]), "missing_required_columns:unit_nav"),
        (lambda df: df.drop(columns=["acc_nav"]), "missing_acc_nav"),
        (lambda df: df.assign(adjusted_nav=df["acc_nav"]), "adjusted_nav_not_allowed"),
        (lambda df: df.assign(date=["2026-01-01", "2026-01-01", "2026-01-03"]), "duplicate_date"),
        (lambda df: df.iloc[[1, 0, 2]].reset_index(drop=True), "date_not_ascending"),
        (lambda df: df.assign(nav=[1.0, 1.02, 1.02]), "nav_unit_nav_mismatch"),
        (lambda df: df.assign(acc_nav=[1.0, None, 1.12]), "acc_nav_incomplete"),
        (lambda df: df.assign(acc_nav=[1.0, 0.0, 1.12]), "acc_nav_non_positive"),
        (lambda df: df.assign(acc_nav=df["unit_nav"]), "acc_nav_matches_unit_nav"),
    ],
)
def test_invalid_frames_are_not_written(
    allowlist_policy: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mutate,
    reason,
) -> None:
    _patch_fetch(monkeypatch, mutate(_valid_nav()))

    result = backfill_acc_nav.run_backfill(
        ["012922"],
        write=True,
        nav_dir=tmp_path,
        allowlist_policy=allowlist_policy,
    )[0]

    assert result.would_write is False
    assert result.wrote is False
    assert result.skip_reason == reason
    assert not (tmp_path / "012922.csv").exists()


def test_rejects_fetch_with_fewer_rows_than_existing_file(
    allowlist_policy: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    existing = pd.DataFrame(
        {
            "date": pd.date_range("2026-01-01", periods=4).strftime("%Y-%m-%d"),
            "nav": [1.0, 1.01, 1.02, 1.03],
        }
    )
    existing.to_csv(tmp_path / "012922.csv", index=False)
    _patch_fetch(monkeypatch, _valid_nav())

    result = backfill_acc_nav.run_backfill(
        ["012922"],
        write=True,
        nav_dir=tmp_path,
        allowlist_policy=allowlist_policy,
    )[0]

    assert result.existing_rows == 4
    assert result.would_write is False
    assert result.wrote is False
    assert result.skip_reason == "fetched_rows_less_than_existing"
    after = pd.read_csv(tmp_path / "012922.csv")
    assert list(after.columns) == ["date", "nav"]


def test_all_equal_acc_nav_is_allowed_when_fetcher_marks_acc_nav_source(
    allowlist_policy: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    df = _valid_nav().assign(acc_nav=lambda x: x["unit_nav"])
    df.attrs.update(
        {
            "acc_nav_available": True,
            "return_basis": "acc_nav",
            "acc_nav_source_indicator": "累计净值走势",
        }
    )
    _patch_fetch(monkeypatch, df)

    result = backfill_acc_nav.run_backfill(
        ["012922"],
        write=True,
        nav_dir=tmp_path,
        allowlist_policy=allowlist_policy,
    )[0]

    assert result.would_write is True
    assert result.wrote is True
    written = pd.read_csv(tmp_path / "012922.csv")
    assert written["acc_nav"].equals(written["unit_nav"])


def test_production_policy_fails_before_fetch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    policy = tmp_path / "production_policy.csv"
    _write_policy(policy, production_code="012922")
    monkeypatch.setattr(backfill_acc_nav.guard.coverage, "build_coverage_rows", _coverage_rows)
    calls = _patch_fetch_fail(monkeypatch)

    with pytest.raises(backfill_acc_nav.BackfillPolicyError, match="production"):
        backfill_acc_nav.run_backfill(["012922"], nav_dir=tmp_path, allowlist_policy=policy)

    assert calls == []
