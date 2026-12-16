"""Generate a manual order estimate from unadjusted Tencent ETF quotes."""

import argparse
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal as D
from decimal import InvalidOperation
import json
from pathlib import Path
import urllib.request

OUT = Path(__file__).resolve().parents[1] / "reports/b2_broad_v1_1"
EQUITY_CODES = ("510300", "510500", "512890")
BOND_CODES = ("511010",)
WEIGHTS = {"510300": D(".2"), "510500": D(".2"), "512890": D(".2"), "511010": D(".4")}
FEE = D(".0005")
QUOTE_TIMEOUT_SECONDS = 8
MAX_QUOTE_RESPONSE_BYTES = 64 * 1024


def _rounded_fee(amount):
    return (amount * FEE).quantize(D("0.01"))


def _parse_quote_response(raw: str) -> tuple[dict, date]:
    expected_symbols = {f"sh{code}": code for code in WEIGHTS}
    quotes = {}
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
                D(fields[index].strip()) for index in (3, 4, 48, 47)
            )
        except (InvalidOperation, ValueError) as exc:
            raise ValueError(f"{symbol}: invalid quote date or numeric field") from exc
        name = fields[1].strip()
        if not name or not all(
            value.is_finite() and value > 0 for value in (current, previous, low, high)
        ):
            raise ValueError(f"{symbol}: invalid quote name or price")
        quotes[code] = (name, quote_date, current, previous, low, high)
    if set(quotes) != set(WEIGHTS):
        raise ValueError("quote response is missing required symbols")
    quote_dates = {quote[1] for quote in quotes.values()}
    if len(quote_dates) != 1:
        raise ValueError("quote response contains mixed dates")
    return quotes, next(iter(quote_dates))


def fetch_quotes() -> tuple[dict, date]:
    url = "https://qt.gtimg.cn/q=" + ",".join("sh" + c for c in WEIGHTS)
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
    return _parse_quote_response(raw)


def plan(cash, holdings, quotes, today, *, quote_date=None):
    cash = D(str(cash))
    if (
        not cash.is_finite()
        or cash < 0
        or set(holdings) != set(WEIGHTS)
        or set(quotes) != set(WEIGHTS)
        or set(EQUITY_CODES) & set(BOND_CODES)
        or set(EQUITY_CODES) | set(BOND_CODES) != set(WEIGHTS)
    ):
        raise ValueError("invalid cash, holdings, quote or asset-class mapping")
    if any(type(q) is not int or q < 0 or q % 100 for q in holdings.values()):
        raise ValueError("holdings must be nonnegative whole lots")
    quote_dates = {q[1] for q in quotes.values()}
    if len(quote_dates) != 1:
        raise ValueError("mixed quote dates")
    inferred_quote_date = next(iter(quote_dates))
    if quote_date is None:
        quote_date = inferred_quote_date
    elif type(quote_date) is not date or quote_date != inferred_quote_date:
        raise ValueError("quote_date does not match the quote payload")
    for c, (_, quote_day, p, prev, low, high) in quotes.items():
        if (
            not 0 <= (today - quote_day).days <= 5
            or not all(v.is_finite() and v > 0 for v in [p, prev, low, high])
            or not low < p < high
        ):
            raise ValueError(f"{c}: stale, missing, invalid or limit quote")
    initial = not any(holdings.values())
    ref = {c: quotes[c][2 if initial else 3] for c in WEIGHTS}
    assets = cash + sum(holdings[c] * ref[c] for c in WEIGHTS)
    if assets <= 0:
        raise ValueError("empty account")
    trades = {
        c: int(assets * w / ref[c] / 100) * 100 - holdings[c]
        for c, w in WEIGHTS.items()
    }
    orders = []

    def record(c, q):
        nonlocal cash
        amount = abs(q) * quotes[c][2]
        fee = _rounded_fee(amount)
        cash -= q * quotes[c][2] + fee
        orders.append(
            dict(
                side="买入" if q > 0 else "卖出",
                code=c,
                name=quotes[c][0],
                shares=abs(q),
                price=float(quotes[c][2]),
                amount=float(amount),
                fee=float(fee),
            )
        )

    for c, q in trades.items():
        if q < 0:
            record(c, q)
    buys = {c: q for c, q in trades.items() if q > 0}
    while (
        sum(q * quotes[c][2] + _rounded_fee(q * quotes[c][2]) for c, q in buys.items())
        > cash
    ):
        c = max(buys, key=lambda c: buys[c] * quotes[c][2])
        buys[c] -= 100
    for c, q in buys.items():
        trades[c] = q
        if q:
            record(c, q)
    market = {c: (holdings[c] + trades[c]) * quotes[c][2] for c in WEIGHTS}
    total = sum(market.values()) + cash
    equity_value = sum(market[code] for code in EQUITY_CODES)
    bond_value = sum(market[code] for code in BOND_CODES)
    return dict(
        quote_date=quote_date.isoformat(),
        cash=float(cash),
        equity_pct=float(100 * equity_value / total),
        bond_pct=float(100 * bond_value / total),
        orders=orders,
    )


def main():
    parser = argparse.ArgumentParser(
        description="人工调仓清单；已有仓位按前收冻结数量，请在次月首个交易日使用。"
    )
    parser.add_argument("--cash", required=True)
    parser.add_argument("--holdings", required=True, help="四代码至份额的 JSON 对象")
    parser.add_argument("--dry-run", action="store_true", help="标记为模拟清单")
    args = parser.parse_args()
    today = datetime.now(timezone(timedelta(hours=8))).date()
    quotes, quote_date = fetch_quotes()
    result = plan(
        args.cash,
        json.loads(args.holdings),
        quotes,
        today,
        quote_date=quote_date,
    )
    result["dry_run"] = args.dry_run
    title = "模拟调仓" if args.dry_run else "人工调仓"
    lines = [
        f"# {title} · {result['quote_date']}",
        "",
        "|方向|代码|名称|份额|参考价|预估金额|手续费|",
        "|---|---|---|---:|---:|---:|---:|",
    ]
    for o in result["orders"]:
        lines.append(
            "|{side}|{code}|{name}|{shares}|{price:.3f}|{amount:.2f}|{fee:.2f}|".format(
                **o
            )
        )
    lines.append(
        "\n股票 {equity_pct:.2f}% · 国债 {bond_pct:.2f}% · 剩余现金 {cash:.2f} 元".format(
            **result
        )
    )
    OUT.mkdir(exist_ok=True, parents=True)
    for suffix, content in [
        ("md", "\n".join(lines)),
        ("json", json.dumps(result, ensure_ascii=False, indent=2)),
    ]:
        path = OUT / f"order_plan_latest.{suffix}"
        tmp = path.with_suffix("." + suffix + ".tmp")
        tmp.write_text(content + "\n", encoding="utf-8")
        tmp.replace(path)
    print("\n".join(lines))


if __name__ == "__main__":
    main()
