from __future__ import annotations

import csv
import json
from datetime import date as dt_date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import portfolio
from api import server
from core import config


def _fund(
    code: str,
    *,
    contract_file: str | None = None,
    detail_file: str | None = None,
) -> dict[str, object]:
    fund: dict[str, object] = {
        "priority": 1,
        "code": code,
        "name": f"基金-{code}",
        "signal_args": ["--fixed", "10"],
    }
    if contract_file is not None:
        fund["contract_file"] = contract_file
    if detail_file is not None:
        fund["detail_file"] = detail_file
    return fund


def _api_setup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    funds: list[dict[str, object]],
) -> tuple[TestClient, Path]:
    results_dir = tmp_path / "results"
    data_dir = tmp_path / "data"
    results_dir.mkdir()
    data_dir.mkdir()
    (data_dir / "fund_names.json").write_text(
        json.dumps({"012922": "基金-012922", "021842": "基金-021842"}),
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "FUNDS", funds)
    monkeypatch.setattr(server, "RESULTS_DIR", results_dir)
    monkeypatch.setattr(server, "DATA", data_dir)
    monkeypatch.setattr(server, "A_SHARE_MARKET_STATE_DIR", tmp_path / "missing_state")
    monkeypatch.setattr(server, "A_SHARE_GP_REPORT_JSON", tmp_path / "missing_gp.json")
    monkeypatch.setattr(server, "A_SHARE_GP_REPORT_MD", tmp_path / "missing_gp.md")
    monkeypatch.setattr(server, "PROJECT_MEMORY_MD", tmp_path / "missing_memory.md")
    server._cache.clear()
    return TestClient(server.app), results_dir


def _write_contract(
    results_dir: Path,
    code: str,
    *,
    filename: str | None = None,
    amount: object = 10,
    eligible: object = True,
    code_ready: object = True,
    contract_ready: object = True,
    nonzero_daily_amount_allowed: object = True,
    allowed_manual_execution: str = "是",
    data_status: str = "complete",
    fields: list[str] | None = None,
) -> Path:
    path = results_dir / (filename or f"test_{code}_contract_recommendation.csv")
    row = {
        "date": dt_date.today().isoformat(),
        "fund_code": code,
        "fund_name": f"基金-{code}",
        "recommendation_amount": amount,
        "allowed_manual_execution": allowed_manual_execution,
        "eligible": eligible,
        "code_ready": code_ready,
        "contract_ready": contract_ready,
        "nonzero_daily_amount_allowed": nonzero_daily_amount_allowed,
        "data_status": data_status,
        "ledger_write_allowed": False,
    }
    fieldnames = fields or list(row)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerow({key: row[key] for key in fieldnames if key in row})
    return path


def _typed_contract_row(code: str = "012922", amount: object = 10) -> dict[str, object]:
    return {
        "date": dt_date.today().isoformat(),
        "fund_code": code,
        "fund_name": f"基金-{code}",
        "recommendation_amount": amount,
        "allowed_manual_execution": "是",
        "eligible": True,
        "code_ready": True,
        "contract_ready": True,
        "nonzero_daily_amount_allowed": True,
        "data_status": "complete",
    }


def _write_legacy_positive(results_dir: Path, code: str) -> None:
    (results_dir / f"test_{code}_today_buy_amount.csv").write_text(
        "date,fund_code,buy_amount,action\n"
        f"{dt_date.today().isoformat()},{code},999,买入 999 元\n",
        encoding="utf-8",
    )


def test_typed_contract_fixture_is_valid_without_authorizing_csv_output() -> None:
    contract = portfolio.evaluate_contract_recommendation_row(
        _typed_contract_row(),
        expected_code="012922",
    )

    assert contract["valid"] is True
    assert contract["action"] == "buy"
    assert contract["amount"] == 10


@pytest.mark.parametrize("contract_ready", [False, "true", 1])
def test_contract_ready_requires_literal_bool_true(contract_ready: object) -> None:
    row = _typed_contract_row()
    row["contract_ready"] = contract_ready

    contract = portfolio.evaluate_contract_recommendation_row(row, expected_code="012922")

    assert contract["valid"] is False
    assert contract["actionable"] is False
    assert contract["action"] == "unavailable"
    assert contract["amount"] == 0


def test_missing_contract_ready_fails_closed() -> None:
    row = _typed_contract_row()
    del row["contract_ready"]

    contract = portfolio.evaluate_contract_recommendation_row(row, expected_code="012922")

    assert contract["valid"] is False
    assert contract["actionable"] is False
    assert contract["action"] == "unavailable"
    assert contract["amount"] == 0


def test_contract_source_accepts_only_explicit_or_contract_named_files(tmp_path: Path) -> None:
    results_dir = tmp_path / "results"
    results_dir.mkdir()
    legacy = _write_contract(
        results_dir,
        "012922",
        filename="test_012922_latest_recommendation.csv",
    )
    target = {
        "code": "012922",
        "detail_file": legacy.name,
        "latest_file": legacy.name,
    }

    assert portfolio.find_contract_recommendation_file(target, results_dir) is None
    assert server._contract_output_file(target, results_dir) is None
    assert portfolio.find_contract_recommendation_file(
        {"code": "012922", "contract_file": legacy.name},
        results_dir,
    ) is None
    assert server._contract_output_file(
        {"code": "012922", "contract_file": legacy.name},
        results_dir,
    ) is None

    named_contract = _write_contract(results_dir, "012922")
    assert portfolio.find_contract_recommendation_file(target, results_dir) == named_contract
    assert server._contract_output_file(target, results_dir) == named_contract
    named_as_detail = {"code": "012922", "detail_file": named_contract.name}
    assert portfolio.find_contract_recommendation_file(named_as_detail, results_dir) is None
    assert server._contract_output_file(named_as_detail, results_dir) is None

    explicit = _write_contract(
        results_dir,
        "012922",
        filename="explicit_contract_source.csv",
    )
    explicit_target = {"code": "012922", "contract_file": explicit.name}
    assert portfolio.find_contract_recommendation_file(explicit_target, results_dir) == explicit
    assert server._contract_output_file(explicit_target, results_dir) == explicit


def test_api_ignores_legacy_positive_csv_without_contract_row(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, results_dir = _api_setup(tmp_path, monkeypatch, [_fund("012922")])
    _write_legacy_positive(results_dir, "012922")

    data = client.get("/api/daily_signal/simple").json()

    assert data["signal"] == "unavailable"
    assert data["signal"] != "execute"
    fund = data["actionable_funds"][0]
    assert fund["buy_amount"] == 0
    assert fund["action"] == "unavailable"
    assert fund["available"] is False


def test_api_ignores_complete_legacy_latest_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    legacy_name = "test_012922_latest_recommendation.csv"
    client, results_dir = _api_setup(
        tmp_path,
        monkeypatch,
        [_fund("012922", detail_file=legacy_name)],
    )
    _write_contract(results_dir, "012922", filename=legacy_name, amount=999)

    data = client.get("/api/daily_signal/simple").json()
    fund = data["actionable_funds"][0]

    assert data["signal"] == "unavailable"
    assert fund["buy_amount"] == 0
    assert fund["action"] == "unavailable"
    assert fund["available"] is False
    assert fund["source_file"] is None


def test_legacy_daily_signals_endpoint_exposes_only_diagnostic_amount(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, results_dir = _api_setup(tmp_path, monkeypatch, [_fund("012922")])
    _write_legacy_positive(results_dir, "012922")

    data = client.get("/api/daily_signals").json()

    assert data["count"] == 1
    item = data["items"][0]
    assert item["diagnostic_buy_amount"] == "999"
    assert item["buy_amount"] == 0
    assert item["action"] == "unavailable"
    assert item["actionable"] is False
    assert item["signal_source"] == "legacy_diagnostic"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("eligible", False),
        ("code_ready", False),
        ("contract_ready", False),
        ("nonzero_daily_amount_allowed", False),
        ("allowed_manual_execution", "否"),
        ("amount", float("nan")),
        ("amount", -1),
    ],
)
def test_api_contract_blockers_fail_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    field: str,
    value: object,
) -> None:
    client, results_dir = _api_setup(tmp_path, monkeypatch, [_fund("012922")])
    kwargs = {field: value}
    _write_contract(results_dir, "012922", **kwargs)

    data = client.get("/api/daily_signal/simple").json()
    fund = data["actionable_funds"][0]

    assert data["signal"] != "execute"
    assert fund["buy_amount"] == 0
    assert fund["action"] == "unavailable"
    assert fund["available"] is False


@pytest.mark.parametrize("contract_ready", [False, "true", 1])
def test_api_contract_ready_variants_cannot_bypass_contract_gate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    contract_ready: object,
) -> None:
    client, results_dir = _api_setup(tmp_path, monkeypatch, [_fund("012922")])
    _write_contract(results_dir, "012922", contract_ready=contract_ready)

    data = client.get("/api/daily_signal/simple").json()
    fund = data["actionable_funds"][0]

    assert data["signal"] == "unavailable"
    assert fund["buy_amount"] == 0
    assert fund["action"] == "unavailable"
    assert fund["available"] is False


def test_api_missing_contract_ready_cannot_bypass_contract_gate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, results_dir = _api_setup(tmp_path, monkeypatch, [_fund("012922")])
    _write_contract(
        results_dir,
        "012922",
        fields=[
            "date",
            "fund_code",
            "fund_name",
            "recommendation_amount",
            "allowed_manual_execution",
            "eligible",
            "code_ready",
            "nonzero_daily_amount_allowed",
            "data_status",
        ],
    )

    data = client.get("/api/daily_signal/simple").json()
    fund = data["actionable_funds"][0]

    assert data["signal"] == "unavailable"
    assert fund["buy_amount"] == 0
    assert fund["action"] == "unavailable"
    assert fund["available"] is False


def test_api_missing_contract_fields_does_not_use_old_amount_field(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, results_dir = _api_setup(tmp_path, monkeypatch, [_fund("012922")])
    _write_contract(
        results_dir,
        "012922",
        fields=["date", "fund_code", "fund_name", "buy_amount"],
    )
    path = results_dir / "test_012922_latest_recommendation.csv"
    path.write_text(
        "date,fund_code,fund_name,buy_amount\n"
        f"{dt_date.today().isoformat()},012922,基金-012922,999\n",
        encoding="utf-8",
    )

    data = client.get("/api/daily_signal/simple").json()
    fund = data["actionable_funds"][0]

    assert data["signal"] != "execute"
    assert fund["buy_amount"] == 0
    assert fund["action"] == "unavailable"


def test_api_malformed_contract_file_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, results_dir = _api_setup(tmp_path, monkeypatch, [_fund("012922")])
    (results_dir / "test_012922_contract_recommendation.csv").write_bytes(b"\xff")

    data = client.get("/api/daily_signal/simple").json()
    fund = data["actionable_funds"][0]

    assert data["signal"] == "unavailable"
    assert fund["buy_amount"] == 0
    assert fund["action"] == "unavailable"
    assert fund["available"] is False


def test_api_rejects_non_allowed_fund_even_with_positive_contract_row(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, results_dir = _api_setup(tmp_path, monkeypatch, [_fund("017641")])
    _write_contract(results_dir, "017641")

    data = client.get("/api/daily_signal/simple").json()

    assert data["signal"] == "no_action"
    assert data["signal"] != "execute"
    assert data["actionable_funds"] == []


def test_api_named_contract_csv_stays_unavailable_without_typed_writer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, results_dir = _api_setup(tmp_path, monkeypatch, [_fund("012922")])
    _write_legacy_positive(results_dir, "012922")
    _write_contract(results_dir, "012922", amount=12)

    data = client.get("/api/daily_signal/simple").json()
    fund = data["actionable_funds"][0]

    assert data["signal"] == "unavailable"
    assert fund["buy_amount"] == 0
    assert fund["action"] == "unavailable"
    assert fund["available"] is False
    assert fund["source_file"].endswith("test_012922_contract_recommendation.csv")


def test_api_zero_contract_csv_stays_unavailable_without_typed_writer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, results_dir = _api_setup(tmp_path, monkeypatch, [_fund("021842")])
    _write_contract(results_dir, "021842", amount=0)

    data = client.get("/api/daily_signal/simple").json()
    fund = data["actionable_funds"][0]

    assert data["signal"] == "unavailable"
    assert data["signal"] != "execute"
    assert fund["buy_amount"] == 0
    assert fund["action"] == "unavailable"
    assert fund["available"] is False


def _portfolio_fund(
    code: str,
    detail_file: str,
    latest_file: str,
    *,
    contract_file: str | None = None,
) -> dict[str, object]:
    fund: dict[str, object] = {
        "priority": 1,
        "code": code,
        "name": f"基金-{code}",
        "role": "测试",
        "detail_file": detail_file,
        "latest_file": latest_file,
        "history_file": f"{code}_history.csv",
    }
    if contract_file is not None:
        fund["contract_file"] = contract_file
    return fund


def test_portfolio_never_sums_legacy_positive_amounts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    results_dir = tmp_path / "results"
    results_dir.mkdir()
    funds = [
        _portfolio_fund("012922", "test_012922_latest_recommendation.csv", "012922_today_buy_amount.csv"),
        _portfolio_fund("021842", "test_021842_latest_recommendation.csv", "021842_today_buy_amount.csv"),
    ]
    monkeypatch.setattr(portfolio, "FUNDS", funds)
    monkeypatch.setattr(portfolio, "RESULTS_DIR", results_dir)
    _write_contract(
        results_dir,
        "012922",
        filename="test_012922_latest_recommendation.csv",
        amount=999,
    )
    _write_contract(
        results_dir,
        "021842",
        filename="test_021842_latest_recommendation.csv",
        amount=999,
    )

    portfolio.main()

    output = capsys.readouterr().out
    assert "组合合计：0 元/日" in output
    with (results_dir / "portfolio_today_recommendation.csv").open(
        encoding="utf-8-sig", newline=""
    ) as fh:
        rows = list(csv.DictReader(fh))
    assert {row["buy_amount"] for row in rows} == {"0"}
    assert {row["action"] for row in rows} == {"unavailable"}


def test_portfolio_contract_csv_stays_unavailable_without_typed_writer(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    results_dir = tmp_path / "results"
    results_dir.mkdir()
    funds = [
        _portfolio_fund(
            "012922",
            "test_012922_latest_recommendation.csv",
            "012922_today_buy_amount.csv",
            contract_file="explicit_contract_source.csv",
        ),
        _portfolio_fund("021842", "test_021842_latest_recommendation.csv", "021842_today_buy_amount.csv"),
    ]
    monkeypatch.setattr(portfolio, "FUNDS", funds)
    monkeypatch.setattr(portfolio, "RESULTS_DIR", results_dir)
    _write_contract(
        results_dir,
        "012922",
        filename="explicit_contract_source.csv",
        amount=12,
    )
    _write_contract(results_dir, "021842", amount=25, eligible=False)
    _write_contract(
        results_dir,
        "021842",
        filename="test_021842_latest_recommendation.csv",
        amount=999,
    )

    portfolio.main()

    output = capsys.readouterr().out
    assert "组合合计：0 元/日" in output
    with (results_dir / "portfolio_today_recommendation.csv").open(
        encoding="utf-8-sig", newline=""
    ) as fh:
        rows = {row["fund_code"]: row for row in csv.DictReader(fh)}
    assert rows["012922"]["buy_amount"] == "0"
    assert rows["012922"]["action"] == "unavailable"
    assert rows["021842"]["buy_amount"] == "0"
    assert rows["021842"]["action"] == "unavailable"
