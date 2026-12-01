"""Generate a manual order estimate from unadjusted Tencent ETF quotes."""

import argparse
from datetime import datetime, timezone, timedelta
from decimal import Decimal as D
import json
from pathlib import Path
import subprocess

OUT = Path(__file__).resolve().parents[1] / "reports/b2_broad_v1_1"
WEIGHTS = {"510300": D(".2"), "510500": D(".2"), "512890": D(".2"), "511010": D(".4")}
FEE = D(".0005")


def fetch_quotes():
    url = "https://qt.gtimg.cn/q=" + ",".join("sh" + c for c in WEIGHTS)
    raw = subprocess.check_output(["curl.exe", "-fsS", "--max-time", "8", url]).decode(
        "gb18030"
    )
    quotes = {}
    for line in raw.strip().splitlines():
        f = line.split('"')[1].split("~")
        quotes[f[2]] = (
            f[1],
            datetime.strptime(f[30], "%Y%m%d%H%M%S").date(),
            *[D(f[i]) for i in [3, 4, 48, 47]],
        )
    return quotes


def plan(cash, holdings, quotes, today):
    cash = D(str(cash))
    if (
        not cash.is_finite()
        or cash < 0
        or set(holdings) != set(WEIGHTS)
        or set(quotes) != set(WEIGHTS)
    ):
        raise ValueError("invalid cash, holdings or missing quote")
    if any(type(q) is not int or q < 0 or q % 100 for q in holdings.values()):
        raise ValueError("holdings must be nonnegative whole lots")
    if len({q[1] for q in quotes.values()}) != 1:
        raise ValueError("mixed quote dates")
    for c, (_, date, p, prev, low, high) in quotes.items():
        if (
            not 0 <= (today - date).days <= 5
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
        fee = amount * FEE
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
    while sum(q * quotes[c][2] * (1 + FEE) for c, q in buys.items()) > cash:
        c = max(buys, key=lambda c: buys[c] * quotes[c][2])
        buys[c] -= 100
    for c, q in buys.items():
        trades[c] = q
        if q:
            record(c, q)
    market = [(holdings[c] + trades[c]) * quotes[c][2] for c in WEIGHTS]
    total = sum(market) + cash
    return dict(
        quote_date=date.isoformat(),
        cash=float(cash),
        equity_pct=float(100 * sum(market[:3]) / total),
        bond_pct=float(100 * market[3] / total),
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
    result = plan(args.cash, json.loads(args.holdings), fetch_quotes(), today)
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
