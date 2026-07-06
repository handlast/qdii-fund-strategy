from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_FIXTURE_DIR = ROOT / "tests" / "fixtures" / "portfolio_validation"
EXPECTED_RETURN_BASIS = "unit_nav_unadjusted_research_only"
EXPECTED_TIMING = "current_immediate_confirm_research_baseline"
MONEY = Decimal("0.01")
RET = Decimal("0.000001")


class BaselineValidationError(Exception):
    """Raised when the portfolio baseline fixture no longer matches the math."""


def _decimal(value: Any, field: str) -> Decimal:
    if isinstance(value, bool):
        raise BaselineValidationError(f"{field} must be numeric")
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, AttributeError) as exc:
        raise BaselineValidationError(f"{field} must be numeric") from exc


def _positive_decimal(value: Any, field: str) -> Decimal:
    number = _decimal(value, field)
    if number <= 0:
        raise BaselineValidationError(f"{field} must be > 0")
    return number


def _iso_date(value: str, field: str) -> str:
    text = str(value).strip()
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError as exc:
        raise BaselineValidationError(f"{field} must be an ISO date") from exc


def _read_csv(path: Path, required_columns: set[str]) -> list[dict[str, str]]:
    if not path.exists():
        raise BaselineValidationError(f"missing fixture file: {path.name}")
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = set(reader.fieldnames or [])
        missing = sorted(required_columns - fieldnames)
        if missing:
            raise BaselineValidationError(f"{path.name} missing columns: {','.join(missing)}")
        return list(reader)


def _read_manifest(fixture_dir: Path) -> dict[str, Any]:
    path = fixture_dir / "manifest.json"
    if not path.exists():
        raise BaselineValidationError("missing manifest.json")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal, parse_int=Decimal)
    except json.JSONDecodeError as exc:
        raise BaselineValidationError("manifest.json is not valid JSON") from exc

    required = {"initial_cash", "return_basis", "production_allowed", "fee_assumptions", "files"}
    missing = sorted(required - set(manifest))
    if missing:
        raise BaselineValidationError(f"manifest missing keys: {','.join(missing)}")
    if manifest["return_basis"] != EXPECTED_RETURN_BASIS:
        raise BaselineValidationError(f"return_basis must be {EXPECTED_RETURN_BASIS}")
    if manifest["production_allowed"] is not False:
        raise BaselineValidationError("production_allowed must be false")
    if manifest.get("execution_timing") != EXPECTED_TIMING:
        raise BaselineValidationError(f"execution_timing must be {EXPECTED_TIMING}")

    _positive_decimal(manifest["initial_cash"], "initial_cash")
    fees = manifest["fee_assumptions"]
    if not isinstance(fees, dict):
        raise BaselineValidationError("fee_assumptions must be an object")
    for key in ("buy_rate", "sell_rate", "min_fee"):
        if key not in fees:
            raise BaselineValidationError(f"fee_assumptions missing {key}")
        number = _decimal(fees[key], f"fee_assumptions.{key}")
        if number < 0:
            raise BaselineValidationError(f"fee_assumptions.{key} must be >= 0")
    return manifest


def _fixture_path(fixture_dir: Path, manifest: dict[str, Any], key: str) -> Path:
    files = manifest["files"]
    if not isinstance(files, dict) or key not in files:
        raise BaselineValidationError(f"manifest files missing {key}")
    root = fixture_dir.resolve()
    path = (fixture_dir / str(files[key])).resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise BaselineValidationError(f"fixture file escapes fixture dir: {key}") from exc
    return path


def _load_nav(rows: list[dict[str, str]]) -> tuple[list[str], dict[tuple[str, str], Decimal]]:
    navs: dict[tuple[str, str], Decimal] = {}
    dates: set[str] = set()
    for i, row in enumerate(rows, start=2):
        nav_date = _iso_date(row["date"], f"nav.csv:{i}.date")
        code = row["code"].strip()
        if not code:
            raise BaselineValidationError(f"nav.csv:{i}.code is blank")
        nav = _positive_decimal(row["nav"], f"nav.csv:{i}.nav")
        key = (nav_date, code)
        if key in navs:
            raise BaselineValidationError(f"duplicate NAV row for {nav_date} {code}")
        navs[key] = nav
        dates.add(nav_date)
    if not navs:
        raise BaselineValidationError("nav.csv has no rows")
    return sorted(dates), navs


def _load_trades(rows: list[dict[str, str]], navs: dict[tuple[str, str], Decimal]) -> dict[str, list[dict[str, Any]]]:
    trades_by_date: dict[str, list[dict[str, Any]]] = {}
    for i, row in enumerate(rows, start=2):
        trade_date = _iso_date(row["date"], f"trades.csv:{i}.date")
        code = row["code"].strip()
        action = row["action"].strip().lower()
        if action not in {"buy", "sell"}:
            raise BaselineValidationError(f"trades.csv:{i}.action must be buy or sell")
        shares = _positive_decimal(row["shares"], f"trades.csv:{i}.shares")
        if (trade_date, code) not in navs:
            raise BaselineValidationError(f"trades.csv:{i} missing matching NAV for {trade_date} {code}")
        trades_by_date.setdefault(trade_date, []).append({"code": code, "action": action, "shares": shares})
    return trades_by_date


def _fee(gross: Decimal, action: str, fees: dict[str, Any]) -> Decimal:
    rate = _decimal(fees[f"{action}_rate"], f"fee_assumptions.{action}_rate")
    min_fee = _decimal(fees["min_fee"], "fee_assumptions.min_fee")
    calculated = gross * rate
    return calculated if calculated >= min_fee else min_fee


def _simulate(
    dates: list[str],
    navs: dict[tuple[str, str], Decimal],
    trades_by_date: dict[str, list[dict[str, Any]]],
    *,
    initial_cash: Decimal,
    fees: dict[str, Any],
) -> list[dict[str, Any]]:
    cash = initial_cash
    previous_value = initial_cash
    positions: dict[str, Decimal] = {}
    computed: list[dict[str, Any]] = []

    for nav_date in dates:
        daily_fees = Decimal("0")
        n_trades = 0
        for trade in trades_by_date.get(nav_date, []):
            code = trade["code"]
            shares = trade["shares"]
            nav = navs[(nav_date, code)]
            gross = shares * nav
            trade_fee = _fee(gross, trade["action"], fees)
            if trade["action"] == "buy":
                cash -= gross + trade_fee
                positions[code] = positions.get(code, Decimal("0")) + shares
            else:
                current = positions.get(code, Decimal("0"))
                if current < shares:
                    raise BaselineValidationError(f"sell exceeds position on {nav_date} {code}")
                cash += gross - trade_fee
                positions[code] = current - shares
            daily_fees += trade_fee
            n_trades += 1

        position_value = Decimal("0")
        n_positions = 0
        for code, shares in positions.items():
            if shares == 0:
                continue
            nav = navs.get((nav_date, code))
            if nav is None:
                raise BaselineValidationError(f"missing NAV for open position {nav_date} {code}")
            position_value += shares * nav
            n_positions += 1

        portfolio_value = cash + position_value
        daily_return = (portfolio_value / previous_value) - Decimal("1") if previous_value > 0 else Decimal("0")
        previous_value = portfolio_value
        computed.append(
            {
                "date": nav_date,
                "cash": cash.quantize(MONEY),
                "position_value": position_value.quantize(MONEY),
                "fees": daily_fees.quantize(MONEY),
                "portfolio_value": portfolio_value.quantize(MONEY),
                "daily_return": daily_return.quantize(RET),
                "n_positions": n_positions,
                "n_trades": n_trades,
            }
        )
    return computed


def _compare_expected(expected_rows: list[dict[str, str]], computed: list[dict[str, Any]]) -> None:
    if len(expected_rows) != len(computed):
        raise BaselineValidationError(f"expected_daily_nav row count mismatch: expected {len(expected_rows)} computed {len(computed)}")

    decimal_fields = ("cash", "position_value", "fees", "portfolio_value", "daily_return")
    integer_fields = ("n_positions", "n_trades")
    for i, (expected, actual) in enumerate(zip(expected_rows, computed), start=2):
        if expected["date"].strip() != actual["date"]:
            raise BaselineValidationError(f"expected_daily_nav.csv:{i}.date expected {expected['date']} computed {actual['date']}")
        for field in decimal_fields:
            value = _decimal(expected[field], f"expected_daily_nav.csv:{i}.{field}")
            if value != actual[field]:
                raise BaselineValidationError(
                    f"expected_daily_nav.csv:{i}.{field} expected {value} computed {actual[field]}"
                )
        for field in integer_fields:
            try:
                value = int(str(expected[field]).strip())
            except ValueError as exc:
                raise BaselineValidationError(f"expected_daily_nav.csv:{i}.{field} must be an integer") from exc
            if value != actual[field]:
                raise BaselineValidationError(
                    f"expected_daily_nav.csv:{i}.{field} expected {value} computed {actual[field]}"
                )


def check_fixture(fixture_dir: Path | str = DEFAULT_FIXTURE_DIR) -> list[dict[str, Any]]:
    fixture_path = Path(fixture_dir)
    manifest = _read_manifest(fixture_path)
    nav_rows = _read_csv(_fixture_path(fixture_path, manifest, "nav"), {"date", "code", "nav"})
    trade_rows = _read_csv(_fixture_path(fixture_path, manifest, "trades"), {"date", "code", "action", "shares"})
    expected_rows = _read_csv(
        _fixture_path(fixture_path, manifest, "expected_daily_nav"),
        {"date", "cash", "position_value", "fees", "portfolio_value", "daily_return", "n_positions", "n_trades"},
    )

    dates, navs = _load_nav(nav_rows)
    trades_by_date = _load_trades(trade_rows, navs)
    computed = _simulate(
        dates,
        navs,
        trades_by_date,
        initial_cash=_positive_decimal(manifest["initial_cash"], "initial_cash"),
        fees=manifest["fee_assumptions"],
    )
    _compare_expected(expected_rows, computed)
    return computed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate the self-contained portfolio baseline fixture.")
    parser.add_argument("--check", action="store_true", help="run validation and exit non-zero on mismatch")
    parser.add_argument("--fixture-dir", default=str(DEFAULT_FIXTURE_DIR), help="fixture directory to validate")
    args = parser.parse_args(argv)

    if not args.check:
        parser.error("only --check is supported")

    try:
        rows = check_fixture(args.fixture_dir)
    except BaselineValidationError as exc:
        print(f"portfolio baseline validation: FAIL\n{exc}", file=sys.stderr)
        return 1
    print(f"portfolio baseline validation: PASS ({len(rows)} days)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
