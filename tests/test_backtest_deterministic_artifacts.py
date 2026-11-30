from __future__ import annotations

import json
import hashlib
from pathlib import Path
import sys

import numpy as np
import pandas as pd
import pytest

from core.backtest.canonical import (
    CanonicalJSONError,
    canonical_json_bytes,
    canonical_json_sha256,
)
from scripts import factor_walkforward as walkforward


def test_canonical_json_ignores_mapping_insertion_order() -> None:
    left = {"periods": [{"test": "2024-02"}], "funds": {"B": 2, "A": 1}}
    right = {"funds": {"A": 1, "B": 2}, "periods": [{"test": "2024-02"}]}

    assert canonical_json_bytes(left) == canonical_json_bytes(right)
    assert canonical_json_sha256(left) == canonical_json_sha256(right)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_canonical_json_rejects_nonfinite_numbers(value: float) -> None:
    with pytest.raises(CanonicalJSONError, match="NaN or Infinity"):
        canonical_json_bytes({"value": value})


def test_canonical_json_rejects_filesystem_paths() -> None:
    with pytest.raises(CanonicalJSONError, match="filesystem paths"):
        canonical_json_bytes({"path": Path("D:/temporary/run")})


def test_walkforward_hash_is_stable_for_nav_mapping_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dates = pd.date_range("2024-01-01", periods=6 * 31, freq="D")
    nav_data: dict[str, pd.Series] = {}
    for index in range(30):
        series = pd.Series(
            1.0 + index * 0.001 + np.arange(len(dates)) * 0.0001,
            index=dates,
        )
        series.attrs["nav_resolution"] = {
            "return_basis": "acc_nav_research_only"
        }
        nav_data[f"F{index:02d}"] = series
    monkeypatch.setattr(
        walkforward,
        "compute_factor_matrix",
        lambda data, factor_names, as_of=None: pd.DataFrame(
            {sorted(factor_names)[0]: np.arange(len(data), dtype=float)},
            index=sorted(data),
        ),
    )
    monkeypatch.setattr(
        walkforward,
        "compute_forward_returns",
        lambda data, _start, _end: pd.Series(
            np.arange(len(data), dtype=float) / 100.0,
            index=sorted(data),
        ),
    )

    first = walkforward.walk_forward_backtest(
        nav_data,
        ["factor"],
        {},
        train_months=2,
        test_months=2,
        top_k=3,
        scheme="equal",
    )
    second = walkforward.walk_forward_backtest(
        dict(reversed(list(nav_data.items()))),
        ["factor"],
        {},
        train_months=2,
        test_months=2,
        top_k=3,
        scheme="equal",
    )

    assert canonical_json_sha256(first) == canonical_json_sha256(second)


def _patch_walkforward_fixture(monkeypatch: pytest.MonkeyPatch, output_dir: Path) -> None:
    dates = pd.date_range("2024-01-01", "2024-04-30", freq="D")
    nav_data: dict[str, pd.Series] = {}
    for index in range(50):
        series = pd.Series(
            1.0 + index * 0.001 + np.arange(len(dates)) * 0.0001,
            index=dates,
        )
        series.attrs["nav_resolution"] = {
            "return_basis": "unit_nav_unadjusted_research_only"
        }
        nav_data[f"F{index:02d}"] = series
    codes = sorted(nav_data)

    monkeypatch.setattr(walkforward, "OUT_DIR", output_dir)
    monkeypatch.setattr(
        walkforward,
        "load_all_nav",
        lambda *_args, **_kwargs: nav_data,
    )
    monkeypatch.setattr(walkforward, "load_registered_factors", lambda: {"f1": {}})
    monkeypatch.setattr(
        walkforward,
        "compute_nav_factors",
        lambda *_args, **_kwargs: {"f1": 1.0},
    )
    monkeypatch.setattr(
        walkforward,
        "compute_factor_matrix",
        lambda _nav, factor_names, as_of=None: pd.DataFrame(
            {factor_names[0]: np.arange(len(codes), dtype=float)},
            index=codes,
        ),
    )
    monkeypatch.setattr(
        walkforward,
        "compute_forward_returns",
        lambda _nav, start_date, _end_date: pd.Series(
            0.01 * pd.Timestamp(start_date).month,
            index=codes,
            dtype=float,
        ),
    )


def test_walkforward_fixed_cli_skips_factor_dependency_and_preserves_gate(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _patch_walkforward_fixture(monkeypatch, tmp_path)

    def fail_factor_path(*_args, **_kwargs):
        pytest.fail("fixed CLI must not load or execute factor ranking")

    monkeypatch.setattr(walkforward, "load_registered_factors", fail_factor_path)
    monkeypatch.setattr(walkforward, "compute_nav_factors", fail_factor_path)
    monkeypatch.setattr(walkforward, "compute_factor_matrix", fail_factor_path)
    monkeypatch.setattr(walkforward, "_weights_for_scheme", fail_factor_path)
    monkeypatch.setattr(walkforward, "_stable_top_funds", fail_factor_path)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "factor_walkforward.py",
            "--train",
            "1",
            "--test",
            "1",
            "--top",
            "1",
            "--min-nav",
            "1",
            "--scheme",
            "fixed",
            "--stdout-json",
        ],
    )

    walkforward.main()

    payload = json.loads(capsys.readouterr().out)
    assert payload["config"]["n_factors"] == 0
    assert [row["scheme"] for row in payload["results"]] == ["fixed"]
    result = payload["results"][0]
    assert result["n_factors"] == 0
    assert result["period_returns"][0] == pytest.approx(
        result["period_benchmark_returns"][0] - 0.002
    )
    assert result["period_returns"][1:] == result["period_benchmark_returns"][1:]
    assert result["alpha_total"] < 0.0
    assert payload["status"] == "BACKTEST_CREDIBILITY_BLOCKED"
    assert payload["research_only"] is True
    assert payload["production_allowed"] is False
    assert payload["gate_snapshot"]["gate_unlock"] is False
    assert not list(tmp_path.rglob("*"))


def test_stdout_json_is_reproducible_and_writes_no_results(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _patch_walkforward_fixture(monkeypatch, tmp_path)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "factor_walkforward.py",
            "--train",
            "1",
            "--test",
            "1",
            "--top",
            "1",
            "--min-nav",
            "1",
            "--scheme",
            "equal",
            "--stdout-json",
        ],
    )

    walkforward.main()
    first = capsys.readouterr()
    walkforward.main()
    second = capsys.readouterr()

    assert first.out == second.out
    assert first.out.endswith("\n")
    payload = json.loads(first.out)
    assert payload["status"] == "BACKTEST_CREDIBILITY_BLOCKED"
    assert payload["research_only"] is True
    assert payload["gate_snapshot"]["gate_unlock"] is False
    assert "run_id" not in payload
    assert "run_at" not in payload
    assert str(tmp_path) not in first.out
    assert canonical_json_sha256(payload) == hashlib.sha256(
        first.out.rstrip("\n").encode("utf-8")
    ).hexdigest()
    assert not list(tmp_path.rglob("*"))


def test_default_artifacts_bind_canonical_result_hash(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _patch_walkforward_fixture(monkeypatch, tmp_path)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "factor_walkforward.py",
            "--train",
            "1",
            "--test",
            "1",
            "--top",
            "1",
            "--min-nav",
            "1",
            "--scheme",
            "equal",
        ],
    )

    walkforward.main()
    capsys.readouterr()

    run_dirs = list((tmp_path / "research_runs").glob("*/"))
    assert len(run_dirs) == 1
    run_dir = run_dirs[0]
    result = json.loads((run_dir / "walkforward_results.json").read_text(encoding="utf-8"))
    run_record = json.loads(
        (run_dir / "walkforward_run_record.json").read_text(encoding="utf-8")
    )
    manifest = json.loads((run_dir / "run_manifest.json").read_text(encoding="utf-8"))
    result_hash = canonical_json_sha256(result)

    assert "run_id" not in result
    assert "run_at" not in result
    assert str(tmp_path) not in json.dumps(result, ensure_ascii=False)
    assert run_record["canonical_result_sha256"] == result_hash
    assert "input_file_sha256" in run_record
    assert "sidecar_sha256" in run_record
    assert manifest["canonical_result_sha256"] == result_hash
    assert manifest["run_dir"] == str(run_dir)


def test_stdout_json_rejection_also_writes_no_results(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(walkforward, "OUT_DIR", tmp_path)
    monkeypatch.setattr(walkforward, "load_all_nav", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(
        sys,
        "argv",
        ["factor_walkforward.py", "--min-nav", "1", "--stdout-json"],
    )

    walkforward.main()
    captured = capsys.readouterr()
    payload = json.loads(captured.out)

    assert payload["calculation_status"] == "nav_contract_rejected"
    assert payload["results"] == []
    assert not list(tmp_path.rglob("*"))
