"""Estimate B2 upgrade-A1/B manual ETF orders with a QDII premium guard.

The quote transport uses only Python's standard library.  This is a manual
order-estimation utility, not a production execution path.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import urllib.request
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

RESEARCH_ONLY = True
GATE_UNLOCK = False

FEE_RATE = Decimal("0.0005")
LOT_SIZE = 100
QUOTE_TIMEOUT_SECONDS = 8
MAX_QUOTE_RESPONSE_BYTES = 64 * 1024
QDII_ASSET = "513500"
PROFILES: dict[str, dict[str, Decimal]] = {
    "upgrade_b": {
        "510300": Decimal("0.15"),
        "510500": Decimal("0.10"),
        "512890": Decimal("0.20"),
        "513500": Decimal("0.15"),
        "511010": Decimal("0.30"),
        "518880": Decimal("0.10"),
    },
    "upgrade_a1": {
        "510300": Decimal("0.20"),
        "510500": Decimal("0.10"),
        "512890": Decimal("0.30"),
        "511010": Decimal("0.30"),
        "518880": Decimal("0.10"),
    },
}
ROLE_GROUPS: dict[str, tuple[str, ...]] = {
    "A 股宽基": ("510300", "510500"),
    "红利低波": ("512890",),
    "美股 QDII": ("513500",),
    "国债": ("511010",),
    "黄金": ("518880",),
}
QDII_FALLBACK_CODES = ("512890", "511010")


def _decimal(value: object, label: str) -> Decimal:
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{label} must be a finite number") from exc
    if not result.is_finite():
        raise ValueError(f"{label} must be a finite number")
    return result


def _rounded_fee(amount: Decimal, fee_rate: Decimal = FEE_RATE) -> Decimal:
    """Round one leg's fee to cents using Decimal arithmetic."""
    if not isinstance(amount, Decimal) or not isinstance(fee_rate, Decimal):
        raise TypeError("fee inputs must use Decimal")
    if not amount.is_finite() or amount < 0 or not fee_rate.is_finite():
        raise ValueError("fee amount must be nonnegative and finite")
    if fee_rate < 0:
        raise ValueError("fee rate must be nonnegative")
    return (amount * fee_rate).quantize(Decimal("0.01"))


def _parse_quote_response(
    raw: str,
    codes: Sequence[str],
) -> tuple[dict[str, tuple[str, date, Decimal, Decimal, Decimal, Decimal]], date]:
    expected_symbols = {f"sh{code}": code for code in codes}
    quotes: dict[str, tuple[str, date, Decimal, Decimal, Decimal, Decimal]] = {}
    for raw_line in raw.strip().splitlines():
        line = raw_line.strip()
        parts = line.split('"')
        if (
            len(parts) != 3
            or not parts[0].startswith("v_")
            or not parts[0].endswith("=")
            or parts[2].strip() not in {"", ";"}
        ):
            raise ValueError("invalid quote response line")
        symbol = parts[0][2:-1]
        expected_code = expected_symbols.get(symbol)
        fields = parts[1].split("~")
        if expected_code is None or len(fields) <= 48:
            raise ValueError(f"{symbol}: unexpected symbol or truncated field list")
        code = fields[2].strip()
        if code != expected_code or code in quotes:
            raise ValueError(f"{symbol}: quote code mismatch or duplicate")
        stamp = fields[30].strip()
        if len(stamp) != 14 or not stamp.isdigit():
            raise ValueError(f"{symbol}: invalid quote timestamp format")
        try:
            quote_date = datetime.strptime(stamp, "%Y%m%d%H%M%S").date()
            current, previous, high, low = (
                Decimal(fields[index].strip()) for index in (3, 4, 48, 47)
            )
        except (InvalidOperation, ValueError) as exc:
            raise ValueError(f"{symbol}: invalid quote date or numeric field") from exc
        name = fields[1].strip()
        if not name or not all(
            value.is_finite() and value > 0
            for value in (current, previous, low, high)
        ):
            raise ValueError(f"{symbol}: invalid quote name or price")
        quotes[code] = (name, quote_date, current, previous, low, high)
    if set(quotes) != set(codes):
        raise ValueError("quote response is missing required symbols")
    quote_dates = {quote[1] for quote in quotes.values()}
    if len(quote_dates) != 1:
        raise ValueError("quote response contains mixed dates")
    return quotes, next(iter(quote_dates))


def fetch_quotes(
    codes: Sequence[str],
) -> tuple[dict[str, tuple[str, date, Decimal, Decimal, Decimal, Decimal]], date]:
    """Fetch current quotes from Tencent without an external curl executable."""
    unique_codes = tuple(dict.fromkeys(codes))
    if not unique_codes:
        raise ValueError("at least one ETF code is required")
    url = "https://qt.gtimg.cn/q=" + ",".join("sh" + code for code in unique_codes)
    with urllib.request.urlopen(url, timeout=QUOTE_TIMEOUT_SECONDS) as response:
        status = getattr(response, "status", None)
        if status is not None and not 200 <= int(status) < 300:
            raise ValueError(f"quote response returned HTTP {status}")
        body = response.read(MAX_QUOTE_RESPONSE_BYTES + 1)
    if len(body) > MAX_QUOTE_RESPONSE_BYTES:
        raise ValueError("quote response exceeds size limit")
    try:
        raw = body.decode("gb18030")
    except UnicodeDecodeError as exc:
        raise ValueError("quote response is not valid GB18030") from exc
    return _parse_quote_response(raw, unique_codes)


def group_weight_percentages(weights: Mapping[str, object]) -> dict[str, float]:
    """Aggregate portfolio weights into the five explicit asset roles."""
    converted = {code: _decimal(value, code) for code, value in weights.items()}
    output: dict[str, float] = {}
    for role, codes in ROLE_GROUPS.items():
        output[role] = float(100 * sum(converted.get(code, Decimal(0)) for code in codes))
    return output


def fetch_latest_qdii_premium_pct(code: str = QDII_ASSET) -> float | None:
    """Try the repository's existing QDII premium adapter; return None on failure."""
    try:
        from core.data_fetcher import fetch_qdii_premium_from_jsl

        frame = fetch_qdii_premium_from_jsl(code)
        if frame is None or frame.empty or "qdii_premium_pct" not in frame.columns:
            return None
        if "date" in frame.columns:
            frame = frame.assign(
                date=frame["date"].astype(str),
            ).sort_values("date")
        value = float(frame["qdii_premium_pct"].dropna().iloc[-1])
        return value if math.isfinite(value) else None
    except Exception:
        return None


def _apply_deadband(
    target_weights: Mapping[str, Decimal],
    current_weights: Mapping[str, Decimal],
    deadband: Decimal,
) -> dict[str, Decimal]:
    effective: dict[str, Decimal] = {}
    for code, target in target_weights.items():
        current = current_weights[code]
        effective[code] = current if abs(target - current) < deadband else target
    return effective


def _apply_qdii_premium_guard(
    target_weights: Mapping[str, Decimal],
    current_weights: Mapping[str, Decimal],
    *,
    premium_pct: object | None,
    premium_source: str,
    max_premium_pct: object,
    fallback_code: str,
    deadband: Decimal,
) -> tuple[dict[str, Decimal], dict[str, Any]]:
    effective = dict(target_weights)
    guard: dict[str, Any] = {
        "applicable": QDII_ASSET in target_weights,
        "blocked": False,
        "adjusted": False,
        "premium_pct": None,
        "premium_source": premium_source,
        "max_premium_pct": float(_decimal(max_premium_pct, "max QDII premium")),
        "fallback_code": fallback_code,
        "redirected_buy_weight": 0.0,
        "reason": "不适用：该方案不含 513500",
    }
    if QDII_ASSET not in target_weights:
        return effective, guard
    if fallback_code not in target_weights or fallback_code == QDII_ASSET:
        raise ValueError("qdii_fallback_code must be another asset in the profile")

    maximum = _decimal(max_premium_pct, "max QDII premium")
    if premium_pct is None:
        blocked = True
        reason = "513500 溢价率查询失败或缺失，按 fail-closed 冻结新增买入"
    else:
        try:
            premium = _decimal(premium_pct, "QDII premium")
        except ValueError:
            blocked = True
            reason = "513500 溢价率无效，按 fail-closed 冻结新增买入"
        else:
            blocked = premium >= maximum
            guard["premium_pct"] = float(premium)
            reason = (
                f"513500 溢价率 {premium}% >= 门槛 {maximum}%"
                if blocked
                else f"513500 溢价率 {premium}% < 门槛 {maximum}%"
            )
    guard["blocked"] = blocked
    if not blocked:
        guard["reason"] = reason
        return effective, guard

    planned_buy = effective[QDII_ASSET] - current_weights[QDII_ASSET]
    if planned_buy > 0 and planned_buy >= deadband:
        effective[QDII_ASSET] = current_weights[QDII_ASSET]
        effective[fallback_code] += planned_buy
        guard["adjusted"] = True
        guard["redirected_buy_weight"] = float(planned_buy)
        guard["reason"] = (
            f"{reason}；原计划新增权重 {planned_buy:.4f} "
            f"回退至 {fallback_code}"
        )
    elif current_weights[QDII_ASSET] > effective[QDII_ASSET]:
        guard["reason"] = (
            f"{reason}；513500 已超配，保留按计划减仓的许可"
        )
    else:
        guard["reason"] = f"{reason}；本轮没有可回退的 513500 新增买单"
    return effective, guard


def _scaled_trade(shares: int, tranche_ratio: Decimal) -> int:
    if shares == 0 or tranche_ratio == 1:
        return shares
    scaled_lots = int(abs(shares) * tranche_ratio / Decimal(LOT_SIZE)) * LOT_SIZE
    return -scaled_lots if shares < 0 else scaled_lots


def plan(
    cash: object,
    holdings: Mapping[str, object],
    quotes: Mapping[str, tuple[str, date, Decimal, Decimal, Decimal, Decimal]],
    today: date,
    *,
    profile: str = "upgrade_b",
    quote_date: date | None = None,
    qdii_premium_pct: float | None = None,
    premium_source: str = "unavailable",
    max_qdii_premium_pct: object = 1.0,
    qdii_fallback_code: str = "512890",
    tranche_ratio: object = 0.5,
    deadband_pct: object = 0.0,
    fee_rate: Decimal = FEE_RATE,
) -> dict[str, Any]:
    """Build a conservative, whole-lot order estimate and final role percentages."""
    if profile not in PROFILES:
        raise ValueError(f"unknown profile: {profile}")
    weights = PROFILES[profile]
    codes = tuple(weights)
    cash_value = _decimal(cash, "cash")
    ratio = _decimal(tranche_ratio, "tranche_ratio")
    deadband = _decimal(deadband_pct, "deadband_pct")
    fee = _decimal(fee_rate, "fee_rate")
    if cash_value < 0:
        raise ValueError("cash must be nonnegative")
    if not 0 < ratio <= 1:
        raise ValueError("tranche_ratio must be in (0, 1]")
    if not 0 <= deadband <= 1:
        raise ValueError("deadband_pct must be between 0 and 1")
    if set(holdings) != set(codes) or set(quotes) != set(codes):
        raise ValueError("holdings and quotes must exactly match the selected profile")
    holding_counts: dict[str, int] = {}
    for code in codes:
        value = holdings[code]
        if type(value) is not int or value < 0 or value % LOT_SIZE:
            raise ValueError("holdings must be nonnegative whole lots")
        holding_counts[code] = value
    quote_dates = {quote[1] for quote in quotes.values()}
    if len(quote_dates) != 1:
        raise ValueError("mixed quote dates")
    inferred_quote_date = next(iter(quote_dates))
    if quote_date is None:
        quote_date = inferred_quote_date
    elif type(quote_date) is not date or quote_date != inferred_quote_date:
        raise ValueError("quote_date does not match the quote payload")
    for code, (_, quote_day, price, previous, low, high) in quotes.items():
        if (
            not 0 <= (today - quote_day).days <= 5
            or not all(
                value.is_finite() and value > 0
                for value in (price, previous, low, high)
            )
            or not low < price < high
        ):
            raise ValueError(f"{code}: stale, missing, invalid or limit quote")

    initial = not any(holding_counts.values())
    reference = {
        code: quotes[code][2 if initial else 3]
        for code in codes
    }
    assets = cash_value + sum(
        holding_counts[code] * reference[code] for code in codes
    )
    if assets <= 0:
        raise ValueError("empty account")
    current_weights = {
        code: holding_counts[code] * reference[code] / assets
        for code in codes
    }
    effective_weights = _apply_deadband(weights, current_weights, deadband)
    effective_weights, guard = _apply_qdii_premium_guard(
        effective_weights,
        current_weights,
        premium_pct=qdii_premium_pct,
        premium_source=premium_source,
        max_premium_pct=max_qdii_premium_pct,
        fallback_code=qdii_fallback_code,
        deadband=deadband,
    )

    full_trades: dict[str, int] = {}
    for code in codes:
        target_lots = int(
            assets * effective_weights[code] / reference[code] / LOT_SIZE
        )
        full_trades[code] = target_lots * LOT_SIZE - holding_counts[code]
    trades = {
        code: _scaled_trade(full_trades[code], ratio)
        for code in codes
    }

    working_cash = cash_value
    orders: list[dict[str, Any]] = []
    final_counts = dict(holding_counts)

    def record(code: str, quantity: int) -> None:
        nonlocal working_cash
        amount = abs(quantity) * quotes[code][2]
        fee_amount = _rounded_fee(amount, fee)
        working_cash -= quantity * quotes[code][2] + fee_amount
        final_counts[code] += quantity
        orders.append(
            {
                "side": "买入" if quantity > 0 else "卖出",
                "code": code,
                "name": quotes[code][0],
                "shares": abs(quantity),
                "price": float(quotes[code][2]),
                "amount": float(amount),
                "fee": float(fee_amount),
            }
        )

    for code, quantity in trades.items():
        if quantity < 0:
            record(code, quantity)
    buys = {code: quantity for code, quantity in trades.items() if quantity > 0}

    def buy_cost() -> Decimal:
        return sum(
            (
                quantity * quotes[code][2]
                + _rounded_fee(quantity * quotes[code][2], fee)
                for code, quantity in buys.items()
            ),
            Decimal(0),
        )

    while buys and buy_cost() > working_cash:
        code = max(buys, key=lambda item: buys[item] * quotes[item][2])
        buys[code] -= LOT_SIZE
        if buys[code] == 0:
            del buys[code]
    for code, quantity in buys.items():
        trades[code] = quantity
        record(code, quantity)
    for code, quantity in trades.items():
        if quantity == 0:
            trades[code] = 0

    market_values = {
        code: final_counts[code] * quotes[code][2]
        for code in codes
    }
    total_value = sum(market_values.values(), Decimal(0)) + working_cash
    actual_group_pct = {
        role: float(
            100
            * sum(
                (market_values.get(code, Decimal(0)) for code in role_codes),
                Decimal(0),
            )
            / total_value
        )
        for role, role_codes in ROLE_GROUPS.items()
    }
    target_group_pct = group_weight_percentages(effective_weights)

    return {
        "research_only": RESEARCH_ONLY,
        "gate_unlock": GATE_UNLOCK,
        "profile": profile,
        "quote_date": quote_date.isoformat(),
        "cash": float(working_cash),
        "orders": orders,
        "holdings_after": final_counts,
        "actual_weight_percent": {
            code: float(100 * market_values[code] / total_value)
            for code in codes
        },
        "group_summary": {
            role: {
                "target_pct": target_group_pct[role],
                "actual_pct": actual_group_pct[role],
            }
            for role in ROLE_GROUPS
        },
        "tranche_ratio": float(ratio),
        "deadband_pct": float(deadband),
        "qdii_guard": guard,
    }


def render_markdown(result: Mapping[str, Any]) -> str:
    title = "B2 全球升级 v1.2 人工调仓清单"
    lines = [
        f"# {title} · {result['profile']} · {result['quote_date']}",
        "",
        "> 🧪 `research_only=true`，`gate_unlock=false`。",
        "> 本清单是人工下单估算，不修改 Gate，也不改变 B2 v1.1 生产默认权重。",
        "",
    ]
    guard = result["qdii_guard"]
    if guard.get("applicable"):
        marker = "⛔" if guard["blocked"] else "✅"
        lines.extend(
            [
                f"> {marker} {guard['reason']}。",
                "",
            ]
        )
    lines.extend(
        [
            "## 订单",
            "",
            "|方向|代码|名称|份额|参考价|预估金额|手续费|",
            "|---|---|---|---:|---:|---:|---:|",
        ]
    )
    if result["orders"]:
        for order in result["orders"]:
            lines.append(
                "|{side}|{code}|{name}|{shares}|{price:.3f}|"
                "{amount:.2f}|{fee:.2f}|".format(**order)
            )
    else:
        lines.append("|—|—|无调仓|0|—|0.00|0.00|")
    lines.extend(
        [
            "",
            "## 调仓后资产角色",
            "",
            "|资产角色|目标占比|调仓后占比|",
            "|---|---:|---:|",
        ]
    )
    for role, values in result["group_summary"].items():
        lines.append(
            f"|{role}|{values['target_pct']:.2f}%|"
            f"{values['actual_pct']:.2f}%|"
        )
    lines.extend(
        [
            "",
            f"剩余现金：{result['cash']:.2f} 元；双批比例："
            f"{result['tranche_ratio']:.2f}；偏离死区："
            f"{100 * result['deadband_pct']:.2f}%。",
            "",
            "费用按单边 0.05% 逐笔用 Decimal 四舍五入到分；买单先减持、"
            "再循环缩减 100 份整数手，确保现金不为负。",
            "",
        ]
    )
    return "\n".join(lines)


def _parse_optional_number(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        parsed = float(value)
    except ValueError:
        return None
    return parsed if math.isfinite(parsed) else None


def _atomic_json_write(payload: Mapping[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="生成 B2 全球升级方案的人工调仓清单。"
    )
    parser.add_argument("--cash", required=True, help="可用现金（元）")
    parser.add_argument("--holdings", required=True, help="代码至 100 份整数手持仓的 JSON")
    parser.add_argument("--profile", choices=tuple(PROFILES), default="upgrade_b")
    parser.add_argument("--max-qdii-premium-pct", default="1.0")
    parser.add_argument(
        "--qdii-premium-pct",
        help="手动传入 513500 当前溢价率；省略时尝试仓库现有查询接口",
    )
    parser.add_argument(
        "--qdii-fallback-code",
        choices=QDII_FALLBACK_CODES,
        default="512890",
    )
    parser.add_argument("--tranche-ratio", default="0.5")
    parser.add_argument("--deadband-pct", default="0.0")
    parser.add_argument("--json-output", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    try:
        parsed_holdings = json.loads(args.holdings)
        if not isinstance(parsed_holdings, dict):
            raise ValueError("holdings must be a JSON object")
        weight_map = PROFILES[args.profile]
        manual_premium = _parse_optional_number(args.qdii_premium_pct)
        if (
            QDII_ASSET in weight_map
            and args.qdii_premium_pct is None
        ):
            premium = fetch_latest_qdii_premium_pct(QDII_ASSET)
            premium_source = "automated_query" if premium is not None else "query_failed"
        elif QDII_ASSET in weight_map:
            premium = manual_premium
            premium_source = "manual" if premium is not None else "invalid_manual"
        else:
            premium = None
            premium_source = "not_applicable"
        quotes, quote_date = fetch_quotes(tuple(weight_map))
        today = datetime.now(timezone(timedelta(hours=8))).date()
        result = plan(
            args.cash,
            parsed_holdings,
            quotes,
            today,
            profile=args.profile,
            quote_date=quote_date,
            qdii_premium_pct=premium,
            premium_source=premium_source,
            max_qdii_premium_pct=args.max_qdii_premium_pct,
            qdii_fallback_code=args.qdii_fallback_code,
            tranche_ratio=args.tranche_ratio,
            deadband_pct=args.deadband_pct,
        )
    except (ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    result["dry_run"] = args.dry_run
    if args.json_output is not None:
        _atomic_json_write(result, args.json_output)
    print(render_markdown(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
