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
LEGACY_EXPECTED_TIMING = "current_immediate_confirm_research_baseline"
MONEY = Decimal("0.01")
RET = Decimal("0.000001")

NEW_MANIFEST_KEYS = {
    "name",
    "initial_cash",
    "production_allowed",
    "return_basis",
    "nav_basis_used",
    "execution_timing",
    "settlement_lag_basis",
    "subscribe_confirm_lag_days",
    "redeem_settlement_lag_days",
    "settlement_holidays",
    "fee_assumptions",
    "short_redemption",
    "baseline_kind",
    "files",
}
NEW_EXPECTED_COLUMNS = {
    "date",
    "cash",
    "confirmed_position_value",
    "pending_subscription_amount",
    "pending_redemption_receivable",
    "total_value",
    "fees",
    "subscribe_fee",
    "redeem_fee",
    "short_redemption_fee",
    "daily_return",
    "n_positions",
    "n_trades",
    "nav_basis_used",
}
FEE_ATTRIBUTION_COLUMNS = {"fees", "subscribe_fee", "redeem_fee", "short_redemption_fee"}


class BaselineValidationError(Exception):
    """Raised when a portfolio baseline fixture no longer matches the math."""


def _decimal(value: Any, field: str) -> Decimal:
    if isinstance(value, bool):
        raise BaselineValidationError(f"{field} must be numeric")
    try:
        text = str(value).strip()
    except AttributeError as exc:
        raise BaselineValidationError(f"{field} must be numeric") from exc
    if text == "":
        raise BaselineValidationError(f"{field} must be numeric")
    try:
        return Decimal(text)
    except InvalidOperation as exc:
        raise BaselineValidationError(f"{field} must be numeric") from exc


def _optional_decimal(value: Any, field: str) -> Decimal | None:
    if value is None or str(value).strip() == "":
        return None
    return _decimal(value, field)


def _positive_decimal(value: Any, field: str) -> Decimal:
    number = _decimal(value, field)
    if number <= 0:
        raise BaselineValidationError(f"{field} must be > 0")
    return number


def _non_negative_decimal(value: Any, field: str) -> Decimal:
    number = _decimal(value, field)
    if number < 0:
        raise BaselineValidationError(f"{field} must be >= 0")
    return number


def _iso_date(value: Any, field: str) -> str:
    text = str(value).strip()
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError as exc:
        raise BaselineValidationError(f"{field} must be an ISO date") from exc


def _optional_iso_date(value: Any, field: str) -> str | None:
    if value is None or str(value).strip() == "":
        return None
    return _iso_date(value, field)


def _read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    if not path.exists():
        raise BaselineValidationError(f"missing fixture file: {path.name}")
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames or [])
        return fieldnames, list(reader)


def _is_new_scenario_manifest(manifest: dict[str, Any]) -> bool:
    return "baseline_kind" in manifest or "nav_basis_used" in manifest or "settlement_lag_basis" in manifest


def _read_manifest(fixture_dir: Path) -> tuple[dict[str, Any], bool]:
    path = fixture_dir / "manifest.json"
    if not path.exists():
        raise BaselineValidationError(f"{fixture_dir.name}: missing manifest.json")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal, parse_int=Decimal)
    except json.JSONDecodeError as exc:
        raise BaselineValidationError("manifest.json is not valid JSON") from exc

    common_required = {"initial_cash", "return_basis", "production_allowed", "files"}
    missing_common = sorted(common_required - set(manifest))
    if missing_common:
        raise BaselineValidationError(f"manifest missing keys: {','.join(missing_common)}")

    is_new = _is_new_scenario_manifest(manifest)
    if is_new:
        missing_new = sorted(NEW_MANIFEST_KEYS - set(manifest))
        if missing_new:
            raise BaselineValidationError(f"manifest missing keys: {','.join(missing_new)}")

    if manifest["production_allowed"] is not False:
        raise BaselineValidationError("production_allowed must be false")
    if manifest["return_basis"] != EXPECTED_RETURN_BASIS:
        raise BaselineValidationError(f"return_basis must be {EXPECTED_RETURN_BASIS}")
    if is_new and manifest["nav_basis_used"] != EXPECTED_RETURN_BASIS:
        raise BaselineValidationError(f"nav_basis_used must be {EXPECTED_RETURN_BASIS}")
    if not is_new and manifest.get("execution_timing") != LEGACY_EXPECTED_TIMING:
        raise BaselineValidationError(f"execution_timing must be {LEGACY_EXPECTED_TIMING}")

    _positive_decimal(manifest["initial_cash"], "initial_cash")
    if not isinstance(manifest["files"], dict):
        raise BaselineValidationError("files must be an object")
    if not isinstance(manifest.get("fee_assumptions"), dict):
        raise BaselineValidationError("fee_assumptions must be an object")

    if not is_new:
        fees = manifest["fee_assumptions"]
        for key in ("buy_rate", "sell_rate", "min_fee"):
            if key not in fees:
                raise BaselineValidationError(f"fee_assumptions missing {key}")
            _non_negative_decimal(fees[key], f"fee_assumptions.{key}")

    return manifest, is_new


def _nav_basis_used(manifest: dict[str, Any]) -> str:
    return str(manifest.get("nav_basis_used") or manifest["return_basis"])


def _fixture_path(fixture_dir: Path, manifest: dict[str, Any], key: str) -> Path:
    files = manifest["files"]
    if key not in files:
        raise BaselineValidationError(f"manifest files missing {key}")
    root = fixture_dir.resolve()
    path = (fixture_dir / str(files[key])).resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise BaselineValidationError(f"fixture file escapes fixture dir: {key}") from exc
    return path


def _nav_value_column(columns: list[str], nav_basis: str) -> str:
    if nav_basis != EXPECTED_RETURN_BASIS:
        raise BaselineValidationError(f"unsupported nav_basis_used: {nav_basis}")
    if "unit_nav" in columns:
        return "unit_nav"
    if "nav" in columns:
        return "nav"
    raise BaselineValidationError("nav.csv missing unit_nav or nav column for unit NAV baseline")


def _load_nav(
    columns: list[str],
    rows: list[dict[str, str]],
    *,
    nav_basis: str,
) -> tuple[list[str], dict[tuple[str, str], Decimal]]:
    for required in ("date", "code"):
        if required not in columns:
            raise BaselineValidationError(f"nav.csv missing columns: {required}")
    value_column = _nav_value_column(columns, nav_basis)

    navs: dict[tuple[str, str], Decimal] = {}
    dates: set[str] = set()
    for i, row in enumerate(rows, start=2):
        nav_date = _iso_date(row["date"], f"nav.csv:{i}.date")
        code = row["code"].strip()
        if not code:
            raise BaselineValidationError(f"nav.csv:{i}.code is blank")
        nav = _positive_decimal(row[value_column], f"nav.csv:{i}.{value_column}")
        key = (nav_date, code)
        if key in navs:
            raise BaselineValidationError(f"duplicate NAV row for {nav_date} {code}")
        navs[key] = nav
        dates.add(nav_date)
    if not navs:
        raise BaselineValidationError("nav.csv has no rows")
    return sorted(dates), navs


def _fee(gross: Decimal, action: str, fees: dict[str, Any]) -> Decimal:
    rate_key = "buy_rate" if action == "buy" else "sell_rate"
    rate = _decimal(fees[rate_key], f"fee_assumptions.{rate_key}")
    min_fee = _decimal(fees["min_fee"], "fee_assumptions.min_fee")
    calculated = gross * rate
    return calculated if calculated >= min_fee else min_fee


def _trade_price(row: dict[str, str], trade_date: str, code: str, navs: dict[tuple[str, str], Decimal], row_number: int) -> Decimal | None:
    for column in ("unit_nav", "nav"):
        value = _optional_decimal(row.get(column), f"trades.csv:{row_number}.{column}")
        if value is not None:
            if value <= 0:
                raise BaselineValidationError(f"trades.csv:{row_number}.{column} must be > 0")
            return value
    return navs.get((trade_date, code))


def _load_trades(
    columns: list[str],
    rows: list[dict[str, str]],
    navs: dict[tuple[str, str], Decimal],
    *,
    manifest: dict[str, Any],
    is_new: bool,
) -> dict[str, list[dict[str, Any]]]:
    if "execution_date" not in columns and "date" not in columns:
        raise BaselineValidationError("trades.csv missing date or execution_date column")
    for required in ("code", "action"):
        if required not in columns:
            raise BaselineValidationError(f"trades.csv missing columns: {required}")

    trades_by_date: dict[str, list[dict[str, Any]]] = {}
    legacy_fee_assumptions = {"buy_rate", "sell_rate", "min_fee"}.issubset(manifest["fee_assumptions"])
    for i, row in enumerate(rows, start=2):
        raw_date = row.get("execution_date") or row.get("date")
        trade_date = _iso_date(raw_date, f"trades.csv:{i}.execution_date")
        code = row["code"].strip()
        if not code:
            raise BaselineValidationError(f"trades.csv:{i}.code is blank")
        action = row["action"].strip().lower()
        if action not in {"buy", "sell"}:
            raise BaselineValidationError(f"trades.csv:{i}.action must be buy or sell")

        price = _trade_price(row, trade_date, code, navs, i)
        amount = _optional_decimal(row.get("amount"), f"trades.csv:{i}.amount")
        shares = _optional_decimal(row.get("shares"), f"trades.csv:{i}.shares")
        if amount is None:
            if shares is None or price is None:
                raise BaselineValidationError(f"trades.csv:{i} requires amount or shares plus NAV")
            amount = shares * price
        if shares is None:
            if price is None:
                raise BaselineValidationError(f"trades.csv:{i} requires shares or a trade NAV")
            shares = amount / price
        if amount <= 0:
            raise BaselineValidationError(f"trades.csv:{i}.amount must be > 0")
        if shares <= 0:
            raise BaselineValidationError(f"trades.csv:{i}.shares must be > 0")

        fee = _optional_decimal(row.get("fee"), f"trades.csv:{i}.fee")
        if fee is None:
            if not legacy_fee_assumptions:
                raise BaselineValidationError(f"trades.csv:{i}.fee is required for scenario fixtures")
            fee = _fee(amount, action, manifest["fee_assumptions"])
        if fee < 0:
            raise BaselineValidationError(f"trades.csv:{i}.fee must be >= 0")

        fee_type = (row.get("fee_type") or "").strip().lower()
        if is_new and fee > 0 and not fee_type:
            fixture_name = str(manifest.get("name") or "scenario")
            raise BaselineValidationError(
                f"{fixture_name}: trades.csv:{i}.fee_type is required when fee > 0"
            )
        if fee_type and fee_type not in {"subscribe", "redeem", "short_redemption"}:
            raise BaselineValidationError(f"trades.csv:{i}.fee_type is unsupported")
        confirm_date = _optional_iso_date(row.get("confirm_date"), f"trades.csv:{i}.confirm_date")
        settlement_date = _optional_iso_date(row.get("settlement_date"), f"trades.csv:{i}.settlement_date")
        if action == "buy":
            confirm_date = confirm_date or trade_date
        else:
            settlement_date = settlement_date or trade_date

        trades_by_date.setdefault(trade_date, []).append(
            {
                "code": code,
                "action": action,
                "amount": amount,
                "shares": shares,
                "fee": fee,
                "fee_type": fee_type,
                "confirm_date": confirm_date,
                "settlement_date": settlement_date,
            }
        )
    return trades_by_date


def _apply_due_confirmations(nav_date: str, pending: list[dict[str, Any]], positions: dict[str, Decimal]) -> list[dict[str, Any]]:
    remaining: list[dict[str, Any]] = []
    for item in pending:
        if item["confirm_date"] <= nav_date:
            positions[item["code"]] = positions.get(item["code"], Decimal("0")) + item["shares"]
        else:
            remaining.append(item)
    return remaining


def _apply_due_receivables(nav_date: str, pending: list[dict[str, Any]], cash: Decimal) -> tuple[list[dict[str, Any]], Decimal]:
    remaining: list[dict[str, Any]] = []
    for item in pending:
        if item["settlement_date"] <= nav_date:
            cash += item["amount"]
        else:
            remaining.append(item)
    return remaining, cash


def _quantized_daily_row(
    *,
    nav_date: str,
    cash: Decimal,
    position_value: Decimal,
    pending_subscription_amount: Decimal,
    pending_redemption_receivable: Decimal,
    total_value: Decimal,
    daily_fees: Decimal,
    subscribe_fee: Decimal,
    redeem_fee: Decimal,
    short_redemption_fee: Decimal,
    daily_return: Decimal,
    n_positions: int,
    n_trades: int,
    nav_basis: str,
) -> dict[str, Any]:
    row = {
        "date": nav_date,
        "cash": cash.quantize(MONEY),
        "confirmed_position_value": position_value.quantize(MONEY),
        "pending_subscription_amount": pending_subscription_amount.quantize(MONEY),
        "pending_redemption_receivable": pending_redemption_receivable.quantize(MONEY),
        "total_value": total_value.quantize(MONEY),
        "fees": daily_fees.quantize(MONEY),
        "subscribe_fee": subscribe_fee.quantize(MONEY),
        "redeem_fee": redeem_fee.quantize(MONEY),
        "short_redemption_fee": short_redemption_fee.quantize(MONEY),
        "daily_return": daily_return.quantize(RET),
        "n_positions": n_positions,
        "n_trades": n_trades,
        "nav_basis_used": nav_basis,
    }
    row["position_value"] = row["confirmed_position_value"]
    row["portfolio_value"] = row["total_value"]
    return row


def _simulate(
    dates: list[str],
    navs: dict[tuple[str, str], Decimal],
    trades_by_date: dict[str, list[dict[str, Any]]],
    *,
    initial_cash: Decimal,
    nav_basis: str,
) -> list[dict[str, Any]]:
    cash = initial_cash
    previous_value = initial_cash
    positions: dict[str, Decimal] = {}
    pending_subscriptions: list[dict[str, Any]] = []
    pending_receivables: list[dict[str, Any]] = []
    computed: list[dict[str, Any]] = []

    for nav_date in dates:
        pending_subscriptions = _apply_due_confirmations(nav_date, pending_subscriptions, positions)
        pending_receivables, cash = _apply_due_receivables(nav_date, pending_receivables, cash)

        daily_fees = Decimal("0")
        subscribe_fee = Decimal("0")
        redeem_fee = Decimal("0")
        short_redemption_fee = Decimal("0")
        n_trades = 0

        for trade in trades_by_date.get(nav_date, []):
            code = trade["code"]
            amount = trade["amount"]
            shares = trade["shares"]
            fee = trade["fee"]
            fee_type = trade["fee_type"]
            if trade["action"] == "buy":
                cash -= amount + fee
                pending_subscriptions.append(
                    {
                        "code": code,
                        "shares": shares,
                        "amount": amount,
                        "confirm_date": trade["confirm_date"],
                    }
                )
            else:
                current = positions.get(code, Decimal("0"))
                if current < shares:
                    raise BaselineValidationError(f"sell exceeds position on {nav_date} {code}")
                positions[code] = current - shares
                pending_receivables.append(
                    {
                        "amount": amount - fee,
                        "settlement_date": trade["settlement_date"],
                    }
                )

            if fee_type == "subscribe":
                subscribe_fee += fee
            elif fee_type == "short_redemption":
                short_redemption_fee += fee
            elif fee_type == "redeem":
                redeem_fee += fee
            daily_fees += fee
            n_trades += 1

        pending_subscriptions = _apply_due_confirmations(nav_date, pending_subscriptions, positions)
        pending_receivables, cash = _apply_due_receivables(nav_date, pending_receivables, cash)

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

        pending_subscription_amount = sum((item["amount"] for item in pending_subscriptions), Decimal("0"))
        pending_redemption_receivable = sum((item["amount"] for item in pending_receivables), Decimal("0"))
        total_value = cash + position_value + pending_redemption_receivable
        daily_return = (total_value / previous_value) - Decimal("1") if previous_value > 0 else Decimal("0")
        previous_value = total_value

        computed.append(
            _quantized_daily_row(
                nav_date=nav_date,
                cash=cash,
                position_value=position_value,
                pending_subscription_amount=pending_subscription_amount,
                pending_redemption_receivable=pending_redemption_receivable,
                total_value=total_value,
                daily_fees=daily_fees,
                subscribe_fee=subscribe_fee,
                redeem_fee=redeem_fee,
                short_redemption_fee=short_redemption_fee,
                daily_return=daily_return,
                n_positions=n_positions,
                n_trades=n_trades,
                nav_basis=nav_basis,
            )
        )
    return computed


def _expected_decimal(
    expected: dict[str, str],
    row_number: int,
    field: str,
    *,
    legacy_field: str | None = None,
    default: Decimal | None = None,
) -> Decimal:
    raw = expected.get(field)
    if (raw is None or str(raw).strip() == "") and legacy_field is not None:
        raw = expected.get(legacy_field)
    if raw is None or str(raw).strip() == "":
        if default is not None:
            return default
        raise BaselineValidationError(f"expected_daily_nav.csv:{row_number}.{field} is required")
    return _decimal(raw, f"expected_daily_nav.csv:{row_number}.{field}")


def _expected_int(expected: dict[str, str], row_number: int, field: str) -> int:
    try:
        return int(str(expected[field]).strip())
    except (KeyError, ValueError) as exc:
        raise BaselineValidationError(f"expected_daily_nav.csv:{row_number}.{field} must be an integer") from exc


def _check_expected_fee_attribution(
    *,
    columns: list[str],
    expected_values: dict[str, Decimal],
    row_number: int,
    nav_date: str,
    fixture_name: str,
    is_new: bool,
) -> None:
    if not is_new and not FEE_ATTRIBUTION_COLUMNS.issubset(columns):
        return

    fees = expected_values["fees"].quantize(MONEY)
    subscribe_fee = expected_values["subscribe_fee"].quantize(MONEY)
    redeem_fee = expected_values["redeem_fee"].quantize(MONEY)
    short_redemption_fee = expected_values["short_redemption_fee"].quantize(MONEY)
    attribution_sum = (subscribe_fee + redeem_fee + short_redemption_fee).quantize(MONEY)
    if fees != attribution_sum:
        raise BaselineValidationError(
            f"{fixture_name}: expected_daily_nav.csv:{row_number} date {nav_date} "
            "fee attribution mismatch: "
            f"fees={fees} subscribe_fee={subscribe_fee} redeem_fee={redeem_fee} "
            f"short_redemption_fee={short_redemption_fee} attribution_sum={attribution_sum}"
        )


def _compare_expected(
    columns: list[str],
    expected_rows: list[dict[str, str]],
    computed: list[dict[str, Any]],
    *,
    manifest: dict[str, Any],
    is_new: bool,
    fixture_name: str,
) -> None:
    if is_new:
        missing = sorted(NEW_EXPECTED_COLUMNS - set(columns))
        if missing:
            raise BaselineValidationError(f"expected_daily_nav.csv missing columns: {','.join(missing)}")
    if len(expected_rows) != len(computed):
        raise BaselineValidationError(
            f"expected_daily_nav row count mismatch: expected {len(expected_rows)} computed {len(computed)}"
        )

    decimal_fields = {
        "cash": (None, None),
        "confirmed_position_value": ("position_value", None),
        "pending_subscription_amount": (None, Decimal("0")),
        "pending_redemption_receivable": (None, Decimal("0")),
        "total_value": ("portfolio_value", None),
        "fees": (None, Decimal("0")),
        "subscribe_fee": (None, Decimal("0")),
        "redeem_fee": (None, Decimal("0")),
        "short_redemption_fee": (None, Decimal("0")),
        "daily_return": (None, None),
    }
    integer_fields = ("n_positions", "n_trades")
    expected_nav_basis = _nav_basis_used(manifest)

    for i, (expected, actual) in enumerate(zip(expected_rows, computed), start=2):
        if expected.get("date", "").strip() != actual["date"]:
            raise BaselineValidationError(
                f"expected_daily_nav.csv:{i}.date expected {expected.get('date', '')} computed {actual['date']}"
            )
        expected_values: dict[str, Decimal] = {}
        for field, (legacy_field, default) in decimal_fields.items():
            value = _expected_decimal(expected, i, field, legacy_field=legacy_field, default=default)
            expected_values[field] = value
        _check_expected_fee_attribution(
            columns=columns,
            expected_values=expected_values,
            row_number=i,
            nav_date=actual["date"],
            fixture_name=fixture_name,
            is_new=is_new,
        )
        for field, value in expected_values.items():
            if value != actual[field]:
                raise BaselineValidationError(
                    f"expected_daily_nav.csv:{i}.{field} expected {value} computed {actual[field]}"
                )
        for field in integer_fields:
            value = _expected_int(expected, i, field)
            if value != actual[field]:
                raise BaselineValidationError(
                    f"expected_daily_nav.csv:{i}.{field} expected {value} computed {actual[field]}"
                )
        nav_basis = (expected.get("nav_basis_used") or expected_nav_basis).strip()
        if nav_basis != actual["nav_basis_used"]:
            raise BaselineValidationError(
                f"expected_daily_nav.csv:{i}.nav_basis_used expected {nav_basis} computed {actual['nav_basis_used']}"
            )


def discover_fixture_dirs(fixture_dir: Path | str = DEFAULT_FIXTURE_DIR) -> list[Path]:
    root = Path(fixture_dir)
    fixture_dirs: list[Path] = []
    if (root / "manifest.json").exists():
        fixture_dirs.append(root)
    if root.exists():
        for child in sorted(path for path in root.iterdir() if path.is_dir()):
            if not (child / "manifest.json").exists():
                raise BaselineValidationError(f"{child.name}: missing manifest.json")
            fixture_dirs.append(child)
    if not fixture_dirs:
        raise BaselineValidationError(f"no portfolio validation fixtures found under {root}")
    return fixture_dirs


def check_fixture(fixture_dir: Path | str = DEFAULT_FIXTURE_DIR) -> list[dict[str, Any]]:
    fixture_path = Path(fixture_dir)
    manifest, is_new = _read_manifest(fixture_path)
    fixture_name = str(manifest.get("name") or fixture_path.name)
    nav_basis = _nav_basis_used(manifest)
    nav_columns, nav_rows = _read_csv(_fixture_path(fixture_path, manifest, "nav"))
    trade_columns, trade_rows = _read_csv(_fixture_path(fixture_path, manifest, "trades"))
    expected_columns, expected_rows = _read_csv(_fixture_path(fixture_path, manifest, "expected_daily_nav"))

    dates, navs = _load_nav(nav_columns, nav_rows, nav_basis=nav_basis)
    trades_by_date = _load_trades(trade_columns, trade_rows, navs, manifest=manifest, is_new=is_new)
    computed = _simulate(
        dates,
        navs,
        trades_by_date,
        initial_cash=_positive_decimal(manifest["initial_cash"], "initial_cash"),
        nav_basis=nav_basis,
    )
    _compare_expected(
        expected_columns,
        expected_rows,
        computed,
        manifest=manifest,
        is_new=is_new,
        fixture_name=fixture_name,
    )
    return computed


def check_all_fixtures(fixture_dir: Path | str = DEFAULT_FIXTURE_DIR) -> dict[str, list[dict[str, Any]]]:
    root = Path(fixture_dir)
    results: dict[str, list[dict[str, Any]]] = {}
    for path in discover_fixture_dirs(root):
        label = "legacy_root" if path.resolve() == root.resolve() else path.name
        results[label] = check_fixture(path)
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate deterministic portfolio accounting baseline fixtures.")
    parser.add_argument("--check", action="store_true", help="run validation and exit non-zero on mismatch")
    parser.add_argument("--fixture-dir", default=str(DEFAULT_FIXTURE_DIR), help="fixture directory to validate")
    args = parser.parse_args(argv)

    if not args.check:
        parser.error("only --check is supported")

    try:
        results = check_all_fixtures(args.fixture_dir)
    except BaselineValidationError as exc:
        print(f"portfolio baseline validation: FAIL\n{exc}", file=sys.stderr)
        return 1
    day_count = sum(len(rows) for rows in results.values())
    print(f"portfolio baseline validation: PASS ({len(results)} fixtures, {day_count} days)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
