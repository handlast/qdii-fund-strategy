from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import pytest

from core import db
from strategies import ledger, position_tracker


ROOT = Path(__file__).resolve().parents[1]

RECORD_DCA_CLI_FORMS = [
    ("subcommand-first", ["record-dca", "--prefix", "legacy"]),
    ("fund-before-subcommand", ["--fund", "012922", "record-dca", "--prefix", "legacy"]),
    ("date-before-subcommand", ["--date", "2026-07-21", "record-dca", "--prefix", "legacy"]),
]


@pytest.mark.parametrize("wrapper", ["run_yfd_012922.bat", "run_guofu_021842.bat"])
def test_wrappers_do_not_auto_call_record_dca(wrapper: str) -> None:
    source = (ROOT / wrapper).read_text(encoding="utf-8").lower()

    assert "record-dca" not in source
    assert "position_tracker.py" not in source
    assert "if %exitcode% equ 0" not in source
    assert source.count('python "') == 1
    assert "exit /b %exitcode%" in source


@pytest.mark.parametrize("buy_amount", [0.01, 999999999.0])
def test_legacy_positive_csv_cannot_write_ledger_directly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    buy_amount: float,
) -> None:
    results_dir = tmp_path / "results"
    results_dir.mkdir()
    prefix = "legacy_012922"
    (results_dir / f"{prefix}_today_buy_amount.csv").write_text(
        "date,fund_code,buy_amount,nav,execution_score\n"
        f"2026-07-21,012922,{buy_amount},1.2345,99\n",
        encoding="utf-8",
    )
    data_dir = tmp_path / "data"
    db_path = data_dir / "positions.db"
    positions_dir = data_dir / "positions"
    positions_dir.mkdir(parents=True)
    history_path = positions_dir / "012922_ledger.csv"
    history_path.write_text(
        "date,action,amount\n2026-07-20,买入,10\n",
        encoding="utf-8",
    )
    db_path.write_bytes(b"historical-ledger")
    history_before = history_path.read_bytes()
    db_before = db_path.read_bytes()
    calls: list[str] = []

    def forbidden(name: str):
        def _forbidden(*args: object, **kwargs: object) -> None:
            calls.append(name)
            raise AssertionError(f"{name} must not be called")

        return _forbidden

    monkeypatch.setattr(ledger, "RESULTS_DIR", results_dir)
    monkeypatch.setattr(ledger, "POSITIONS_DIR", positions_dir)
    monkeypatch.setattr(db, "DB_PATH", db_path)
    monkeypatch.setattr(ledger.pd, "read_csv", forbidden("read_csv"))
    monkeypatch.setattr(ledger, "load_ledger", forbidden("load_ledger"))
    monkeypatch.setattr(ledger, "record_trade", forbidden("record_trade"))
    monkeypatch.setattr(ledger, "db_insert_trade", forbidden("insert_trade"))

    with pytest.raises(RuntimeError, match="autowrite is disabled"):
        ledger.record_dca_from_csv(prefix=prefix)

    assert calls == []
    assert history_path.read_bytes() == history_before
    assert db_path.read_bytes() == db_before


@pytest.mark.parametrize(("_form", "cli_args"), RECORD_DCA_CLI_FORMS)
def test_record_dca_cli_exits_before_database_or_ledger_writes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    _form: str,
    cli_args: list[str],
) -> None:
    db_path = tmp_path / "data" / "positions.db"
    calls: list[str] = []

    def mark(name: str):
        def _mark(*args: object, **kwargs: object) -> None:
            calls.append(name)

        return _mark

    monkeypatch.setattr(db, "DB_PATH", db_path)
    monkeypatch.setattr(position_tracker, "init_db", mark("init_db"))
    monkeypatch.setattr(db, "migrate_csv_to_db", mark("migrate_csv_to_db"))
    monkeypatch.setattr(db, "get_connection", mark("get_connection"))
    monkeypatch.setattr(
        position_tracker,
        "record_dca_from_csv",
        mark("record_dca_from_csv"),
    )
    monkeypatch.setattr(position_tracker, "record_trade", mark("record_trade"))
    monkeypatch.setattr(ledger, "db_insert_trade", mark("insert_trade"))
    monkeypatch.setattr(
        sys,
        "argv",
        ["position_tracker.py", *cli_args],
    )

    with pytest.raises(SystemExit) as exc_info:
        position_tracker.main()

    assert exc_info.value.code == 2
    assert "record-dca is disabled" in capsys.readouterr().err
    assert calls == []
    assert not db_path.exists()


@pytest.mark.parametrize(("_form", "cli_args"), RECORD_DCA_CLI_FORMS)
def test_direct_record_dca_script_exits_before_project_imports_or_writes(
    tmp_path: Path,
    _form: str,
    cli_args: list[str],
) -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-X",
            "importtime",
            str(ROOT / "strategies" / "position_tracker.py"),
            *cli_args,
        ],
        cwd=tmp_path,
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 2
    assert "record-dca is disabled" in result.stderr
    for module_name in (
        "core.config",
        "core.db",
        "strategies.ledger",
        "strategies.t_signal",
        "strategies.snapshot",
    ):
        assert module_name not in result.stderr
    assert list(tmp_path.iterdir()) == []


def test_snapshot_output_still_creates_its_directory_when_used(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    positions_dir = tmp_path / "data" / "positions"
    monkeypatch.setattr(ledger, "POSITIONS_DIR", positions_dir)

    ledger.save_position_snapshot("012922", {"current_nav": 1.2345})

    assert (positions_dir / "012922_position.csv").exists()


@pytest.mark.parametrize(
    ("args", "expected_action"),
    [
        (argparse.Namespace(command="snapshot", fund="012922"), "snapshot"),
        (argparse.Namespace(command="recommend", fund="012922", days=14), "recommend"),
    ],
)
def test_snapshot_and_recommend_cli_paths_remain_enabled(
    monkeypatch: pytest.MonkeyPatch,
    args: argparse.Namespace,
    expected_action: str,
) -> None:
    calls: list[str] = []

    monkeypatch.setattr(position_tracker, "parse_args", lambda: args)
    monkeypatch.setattr(position_tracker, "init_db", lambda: calls.append("init_db"))
    monkeypatch.setattr(db, "migrate_csv_to_db", lambda: calls.append("migrate_csv_to_db"))
    monkeypatch.setattr(
        position_tracker,
        "snapshot_from_csv",
        lambda **kwargs: calls.append("snapshot") or [],
    )

    monkeypatch.setattr(
        position_tracker,
        "generate_recommendation",
        lambda *args, **kwargs: calls.append("recommend") or {"fund_code": "012922"},
    )
    monkeypatch.setattr(position_tracker, "print_recommendation", lambda rec: None)

    position_tracker.main()

    assert calls == ["init_db", "migrate_csv_to_db", expected_action]
