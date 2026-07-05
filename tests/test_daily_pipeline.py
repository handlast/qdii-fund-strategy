from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import daily_pipeline


def test_resolve_signal_targets_uses_current_position_csvs(tmp_path, monkeypatch) -> None:
    data_dir = tmp_path / "data"
    positions_dir = data_dir / "positions"
    positions_dir.mkdir(parents=True)
    (positions_dir / "021842_position.csv").write_text(
        "fund_code,total_shares,current_value\n021842,10,100\n",
        encoding="utf-8",
    )
    (positions_dir / "012922_position.csv").write_text(
        "fund_code,total_shares,current_value\n012922,5,50\n",
        encoding="utf-8",
    )
    (positions_dir / "000001_position.csv").write_text(
        "fund_code,total_shares,current_value\n000001,0,0\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(daily_pipeline, "DATA_DIR", data_dir)
    monkeypatch.setattr(
        daily_pipeline,
        "FUNDS",
        [
            {
                "priority": 2,
                "code": "021842",
                "name": "B fund",
                "latest_file": "b_021842_today_buy_amount.csv",
                "signal_args": ["--primary-strategy", "pause_dynamic"],
            },
            {
                "priority": 1,
                "code": "012922",
                "name": "A fund",
                "latest_file": "a_012922_today_buy_amount.csv",
                "signal_args": ["--fixed", "10"],
            },
        ],
    )

    targets = daily_pipeline.resolve_signal_targets()

    assert [target.code for target in targets] == ["012922", "021842"]
    assert targets[0].output_prefix == "a"
    assert targets[0].extra_args == ("--fixed", "10")
    assert targets[1].output_prefix == "b"
    assert targets[1].source.startswith("position_csv:")


def test_resolve_signal_targets_explicit_fund_uses_request_source(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(daily_pipeline, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(
        daily_pipeline,
        "FUNDS",
        [
            {
                "priority": 1,
                "code": "012922",
                "name": "A fund",
                "latest_file": "a_012922_today_buy_amount.csv",
                "signal_args": ["--fixed", "10"],
            }
        ],
    )

    targets = daily_pipeline.resolve_signal_targets("12922")

    assert len(targets) == 1
    assert targets[0].code == "012922"
    assert targets[0].source == "request"
    assert targets[0].output_prefix == "a"


def test_run_daily_signals_single_target_limits_snapshot(monkeypatch) -> None:
    calls: list[tuple[str, list[str]]] = []

    def fake_stream(label: str, command: list[str]) -> int:
        calls.append((label, command))
        return 0

    monkeypatch.setattr(daily_pipeline, "_stream_command", fake_stream)
    target = daily_pipeline.SignalTarget(
        code="012922",
        name="A fund",
        output_prefix="a",
        extra_args=("--fixed", "10"),
        source="request",
    )

    rc = daily_pipeline._run_daily_signals((target,))

    assert rc == 0
    assert [label for label, _command in calls] == ["daily_signal:012922", "position_snapshot"]
    assert "--valuation-csv" in calls[0][1]
    valuation_idx = calls[0][1].index("--valuation-csv")
    assert calls[0][1][valuation_idx + 1].endswith("data\\sp500_valuation.csv")
    assert calls[0][1][-2:] == ["--fixed", "10"]
    assert calls[1][1][-2:] == ["--fund", "012922"]


def test_main_signals_fast_daily_passes_strategy_flag_without_heavy_tasks(monkeypatch) -> None:
    calls: list[tuple[str, list[str]]] = []

    def fake_stream(label: str, command: list[str]) -> int:
        calls.append((label, command))
        return 0

    target = daily_pipeline.SignalTarget(
        code="012922",
        name="A fund",
        output_prefix="a",
        extra_args=(),
        source="request",
    )

    monkeypatch.setattr(daily_pipeline, "_stream_command", fake_stream)
    monkeypatch.setattr(daily_pipeline, "resolve_signal_targets", lambda signal_fund="": (target,))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "daily_pipeline.py",
            "signals",
            "--signal-fund",
            "012922",
            "--skip-market",
            "--skip-llm",
            "--fast-daily",
        ],
    )

    rc = daily_pipeline.main()

    assert rc == 0
    assert [label for label, _command in calls] == ["daily_fetch", "daily_signal:012922", "position_snapshot"]
    assert calls[0][1][2] == "signals"
    assert "--skip-market" in calls[0][1]
    assert "--skip-llm" in calls[0][1]
    assert "--fast-daily" in calls[1][1]
    all_args = " ".join(" ".join(command) for _label, command in calls)
    assert "market_fetch.py" not in all_args
    assert "batch_llm_score.py" not in all_args


def test_main_signals_only_bypasses_daily_fetch_and_passes_fast_daily(monkeypatch) -> None:
    calls: list[tuple[str, list[str]]] = []

    def fake_stream(label: str, command: list[str]) -> int:
        calls.append((label, command))
        return 0

    target = daily_pipeline.SignalTarget(
        code="012922",
        name="A fund",
        output_prefix="a",
        extra_args=(),
        source="request",
    )

    monkeypatch.setattr(daily_pipeline, "_stream_command", fake_stream)
    monkeypatch.setattr(daily_pipeline, "resolve_signal_targets", lambda signal_fund="": (target,))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "daily_pipeline.py",
            "signals",
            "--signals-only",
            "--signal-fund",
            "012922",
            "--fast-daily",
        ],
    )

    rc = daily_pipeline.main()

    assert rc == 0
    assert [label for label, _command in calls] == ["daily_signal:012922", "position_snapshot"]
    assert "--fast-daily" in calls[0][1]
    assert calls[1][1][-2:] == ["--fund", "012922"]
    all_args = " ".join(" ".join(command) for _label, command in calls)
    assert "daily_fetch.py" not in all_args
    assert "market_fetch.py" not in all_args
    assert "batch_llm_score.py" not in all_args
    assert "news" not in all_args
    assert "report_fetch" not in all_args
    assert "report_mine" not in all_args
