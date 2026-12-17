"""Generate the B2 v1.0 paper-only rebalance plan."""

from __future__ import annotations

import argparse
import csv
import json
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_FLOOR
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REGISTRY = ROOT / "data/research/unified_etf_registry.json"
DEFAULT_PRICES = ROOT / "data/research/etf_hfq_2023_2026/etf_hfq_close.csv"
DEFAULT_MARKDOWN = ROOT / "reports/v1_release/rebalance_plan_latest.md"
DEFAULT_JSON = ROOT / "reports/v1_release/rebalance_plan_latest.json"
BOND_CODE = "511010"
BOND_NAME = "国债ETF"
EQUITY_WEIGHT = Decimal("0.60")
BOND_WEIGHT = Decimal("0.40")
FEE_RATE = Decimal("0.0005")
LOT_SIZE = 100


def _decimal(value: Any, label: str, *, positive: bool = False) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"invalid {label}: {value!r}") from None
    if not result.is_finite() or result < 0:
        raise ValueError(f"invalid {label}: {value!r}")
    if positive and result == 0:
        raise ValueError(f"invalid {label}: value must be positive")
    return result


def load_registry(path: Path = DEFAULT_REGISTRY) -> dict[str, str]:
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    rows = payload.get("etfs") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError("registry must contain an etfs list")

    names: dict[str, str] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("registry ETF entries must be objects")
        code = str(row.get("etf_code", ""))
        name = str(row.get("etf_name", "")).strip()
        if len(code) != 6 or not code.isdigit() or code == BOND_CODE or not name:
            raise ValueError(f"invalid registry ETF entry: {row!r}")
        if code in names:
            raise ValueError(f"duplicate registry ETF code: {code}")
        names[code] = name
    if len(names) != 27:
        raise ValueError("registry must contain exactly 27 industry ETFs")
    return names


def load_holdings(path: Path | None) -> dict[str, int]:
    if path is None:
        return {}
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(payload, dict):
        raise ValueError("holdings JSON must be an object of code -> shares")

    holdings: dict[str, int] = {}
    for raw_code, shares in payload.items():
        code = str(raw_code)
        if not isinstance(shares, int) or isinstance(shares, bool) or shares < 0:
            raise ValueError(f"holding {code!r} must be a non-negative integer")
        holdings[code] = shares
    return holdings


def load_latest_prices(
    path: Path = DEFAULT_PRICES,
    industry_codes: Sequence[str] | None = None,
    *,
    allow_hfq_research_only: bool = False,
) -> tuple[str, dict[str, Decimal]]:
    if "hfq" in path.as_posix().lower() and not allow_hfq_research_only:
        raise ValueError(
            "refusing to build an executable lot plan from hfq prices; "
            "provide unadjusted current/close prices or explicitly pass "
            "--allow-hfq-research-only"
        )
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        candidates: list[tuple[date, int, dict[str, str]]] = []
        for row_number, row in enumerate(reader):
            raw_date = str(row.get("date", "")).strip()
            try:
                row_date = date.fromisoformat(raw_date)
            except ValueError:
                raise ValueError(
                    f"invalid price date on CSV row {row_number + 2}: {raw_date!r}"
                ) from None
            candidates.append((row_date, row_number, row))
    if not candidates:
        raise ValueError("price CSV has no data rows")

    as_of, _, latest = max(candidates, key=lambda item: (item[0], item[1]))

    headers = [header for header in latest if header and header != "date"]
    required = list(industry_codes) + [BOND_CODE] if industry_codes else headers
    missing = [code for code in required if code not in latest]
    if missing:
        raise ValueError(f"latest price row is missing codes: {missing}")
    prices = {
        code: _decimal(latest[code], f"latest close for {code}", positive=True)
        for code in required
    }
    return as_of.isoformat(), prices


def _whole_lots(amount: Decimal, price: Decimal) -> int:
    return int(amount / (price * LOT_SIZE)) * LOT_SIZE


def build_plan(
    registry: Mapping[str, str],
    cash: Decimal,
    holdings: Mapping[str, int],
    prices: Mapping[str, Decimal],
    as_of: str,
) -> dict[str, Any]:
    all_names = dict(registry)
    all_names[BOND_CODE] = BOND_NAME
    codes = set(all_names)
    if set(prices) != codes:
        raise ValueError("price codes must exactly match the 27 ETFs and 511010")
    unknown = set(holdings) - codes
    if unknown:
        raise ValueError(f"holdings contain unsupported assets: {sorted(unknown)}")

    initial_cash = _decimal(cash, "cash")
    checked_prices = {
        code: _decimal(prices[code], f"close for {code}", positive=True)
        for code in all_names
    }
    portfolio_value = initial_cash + sum(
        checked_prices[code] * holdings.get(code, 0) for code in all_names
    )
    if portfolio_value <= 0:
        raise ValueError("portfolio value must be positive")

    rows = []
    for code, name in all_names.items():
        weight = BOND_WEIGHT if code == BOND_CODE else EQUITY_WEIGHT / 27
        target_amount = portfolio_value * weight
        current_shares = holdings.get(code, 0)
        target_shares = _whole_lots(target_amount, checked_prices[code])
        trade_shares = target_shares - current_shares
        rows.append(
            {
                "etf_code": code,
                "etf_name": name,
                "latest_close": checked_prices[code],
                "target_weight": weight,
                "target_amount": target_amount,
                "current_shares": current_shares,
                "target_shares": target_shares,
                "trade_shares": trade_shares,
                "estimated_fee": Decimal("0"),
            }
        )

    sell_rows = [row for row in rows if row["trade_shares"] < 0]
    buy_rows = [row for row in rows if row["trade_shares"] > 0]
    sell_amount = sum(
        -row["trade_shares"] * row["latest_close"] for row in sell_rows
    )
    sell_fees = sum(
        -row["trade_shares"] * row["latest_close"] * FEE_RATE
        for row in sell_rows
    )
    available_buy_cash = initial_cash + sell_amount - sell_fees
    desired_buy_cost = sum(
        row["trade_shares"]
        * row["latest_close"]
        * (Decimal("1") + FEE_RATE)
        for row in buy_rows
    )
    if desired_buy_cost > available_buy_cash and buy_rows:
        scale = max(available_buy_cash, Decimal("0")) / desired_buy_cost
        for row in buy_rows:
            desired_shares = row["trade_shares"]
            adjusted_shares = int(
                (desired_shares * scale / Decimal(LOT_SIZE)).to_integral_value(
                    rounding=ROUND_FLOOR
                )
            ) * LOT_SIZE
            adjusted_shares = min(adjusted_shares, desired_shares)
            row["trade_shares"] = adjusted_shares
            row["target_shares"] = row["current_shares"] + adjusted_shares

    for row in rows:
        row["estimated_fee"] = (
            abs(row["trade_shares"]) * row["latest_close"] * FEE_RATE
        )
    estimated_fees = sum((row["estimated_fee"] for row in rows), Decimal("0"))
    buy_amount = sum(
        row["trade_shares"] * row["latest_close"] for row in buy_rows
    )
    reserved_cash = initial_cash + sell_amount - buy_amount - estimated_fees
    if reserved_cash < 0:
        raise ValueError("buy-order adjustment failed to reserve transaction fees")

    return {
        "schema": "b2-rebalance-plan-v1",
        "mode": "paper_only",
        "research_only": True,
        "trade_execution": False,
        "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
        "as_of": as_of,
        "rebalance_frequency": "monthly",
        "allocation": {"industry_etfs": EQUITY_WEIGHT, BOND_CODE: BOND_WEIGHT},
        "lot_size": LOT_SIZE,
        "fee_rate_one_way": FEE_RATE,
        "cash_before": initial_cash,
        "portfolio_value_before": portfolio_value,
        "buy_amount": buy_amount,
        "sell_amount": sell_amount,
        "estimated_friction_cost": estimated_fees,
        "reserved_cash_balance": reserved_cash,
        "cash_shortfall": max(-reserved_cash, Decimal("0")),
        "rows": rows,
    }


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    return value


def render_markdown(plan: Mapping[str, Any]) -> str:
    lines = [
        "# B2 v1.0 月度模拟调仓清单",
        "",
        "仅供模拟研究；Gate 保持阻断，不连接券商，不执行交易。",
        "",
        f"- 价格日期：{plan['as_of']}",
        "- 配置：27 只行业 ETF 等权合计 60%，`511010` 40%。",
        f"- 调仓前总权益：{plan['portfolio_value_before']:.2f} 元",
        f"- 预计摩擦成本：{plan['estimated_friction_cost']:.2f} 元",
        f"- 预计预留现金余额：{plan['reserved_cash_balance']:.2f} 元",
        "- 目标股数按 100 份向下取整；正数为买入，负数为卖出。",
        "",
        "| 代码 | 名称 | 最新收盘 | 目标权重 | 当前股数 | 目标股数 | "
        "交易股数 | 预估费用 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in plan["rows"]:
        lines.append(
            f"| {row['etf_code']} | {row['etf_name']} | "
            f"{row['latest_close']:.3f} | {row['target_weight']:.4%} | "
            f"{row['current_shares']} | {row['target_shares']} | "
            f"{row['trade_shares']:+d} | {row['estimated_fee']:.2f} |"
        )
    if plan["cash_shortfall"]:
        lines.extend(
            [
                "",
                f"警告：按公式交易后现金不足 {plan['cash_shortfall']:.2f} 元；"
                "该计划仅用于暴露资金约束。",
            ]
        )
    return "\n".join(lines) + "\n"


def write_plan(
    plan: Mapping[str, Any],
    markdown_path: Path = DEFAULT_MARKDOWN,
    json_path: Path = DEFAULT_JSON,
) -> tuple[Path, Path]:
    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    markdown_path.write_text(render_markdown(plan), encoding="utf-8")
    json_path.write_text(
        json.dumps(_jsonable(dict(plan)), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return markdown_path, json_path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    parser.add_argument("--prices", type=Path, default=DEFAULT_PRICES)
    parser.add_argument("--cash", default="100000.0", help="Simulation cash")
    parser.add_argument(
        "--allow-hfq-research-only",
        action="store_true",
        help="Explicitly allow an hfq price source for paper-only research output",
    )
    parser.add_argument(
        "--holdings",
        type=Path,
        help='Optional JSON object in the form {"etf_code": shares}',
    )
    args = parser.parse_args(argv)

    registry = load_registry(args.registry)
    holdings = load_holdings(args.holdings)
    as_of, prices = load_latest_prices(
        args.prices,
        list(registry),
        allow_hfq_research_only=args.allow_hfq_research_only,
    )
    plan = build_plan(registry, Decimal(args.cash), holdings, prices, as_of)
    markdown_path, json_path = write_plan(plan)
    print(
        f"{markdown_path}; {json_path}; mode={plan['mode']}; "
        f"reserved_cash={plan['reserved_cash_balance']:.2f}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
