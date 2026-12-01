"""Offline monthly ETF replay. Adjusted prices are also the lot-sizing units."""

import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/research/etf_broad_hfq_2019_2026/close.csv"
OUT = ROOT / "reports/b2_broad_v1_1"
CODES = ["510300", "510500", "512890", "511010"]
STRATEGIES = {
    "Broad-60/40": [0.2, 0.2, 0.2, 0.4],
    "Bond-Only": [0, 0, 0, 1],
    "HS300-Only": [1, 0, 0, 0],
}
INITIAL = 100000.0


def replay(prices, weights, cost=0.0005, lot=100, initial=INITIAL, rule="monthly"):
    weights = np.asarray(weights)
    cash = initial
    shares = np.zeros(len(weights))
    records = []
    previous = None
    pending = True
    for date, row in prices.iterrows():
        p = row.to_numpy()
        trade = np.zeros(len(weights))
        if pending:
            reference = p if previous is None else prices.loc[previous].to_numpy()
            target = (cash + shares @ reference) * weights / reference
            if lot:
                target = np.floor(target / lot) * lot
            trade = target - shares
            buys = np.maximum(trade, 0)
            sells = np.maximum(-trade, 0)
            available = cash + sells @ p * (1 - cost)
            if buys @ p * (1 + cost) > available + 1e-9:
                if lot:
                    while buys @ p * (1 + cost) > available + 1e-9:
                        buys[np.argmax(buys * p)] -= lot
                else:
                    buys *= available / (buys @ p * (1 + cost))
            trade = buys - sells
        previous = date
        turnover = abs(trade) @ p
        fee = cost * turnover
        cash -= trade @ p + fee
        shares += trade
        actual = shares * p / (cash + shares @ p)
        if rule == "threshold":
            pending = (
                max(
                    max(abs(actual - weights)),
                    abs(actual[:3].sum() - weights[:3].sum()),
                )
                > 0.05
            )
        elif rule in ("monthly", "quarterly"):
            period = "M" if rule == "monthly" else "Q"
            next_index = len(records) + 1
            pending = next_index < len(prices) and prices.index[next_index].to_period(
                period
            ) != date.to_period(period)
        else:
            raise ValueError("unknown rebalance rule")
        record = dict(
            date=date, fee=fee, cash=cash, assets=cash + shares @ p, turnover=turnover
        )
        for i, code in enumerate(prices.columns):
            record.update(
                {
                    f"price_{code}": p[i],
                    f"shares_{code}": shares[i],
                    f"trade_{code}": trade[i],
                }
            )
        records.append(record)
    return pd.DataFrame(records).set_index("date")


def metrics(frame, opening):
    assets = frame.assets
    values = np.r_[opening, assets]
    returns = np.diff(values) / values[:-1]
    years = len(frame) / 252
    total = values[-1] / opening - 1
    annual = (1 + total) ** (1 / years) - 1
    drawdown = min(values / np.maximum.accumulate(values) - 1)
    return dict(
        total=total,
        annual=annual,
        sharpe=returns.mean() / returns.std(ddof=1) * np.sqrt(252),
        mdd=drawdown,
        calmar=annual / -drawdown if drawdown else None,
        turnover=(frame.turnover / values[:-1]).sum() / years,
        cash=(frame.cash / assets).mean(),
    )


def main():
    prices = pd.read_csv(DATA, index_col="date", parse_dates=True)[CODES]
    OUT.mkdir(parents=True, exist_ok=True)
    summary, yearly = [], []
    for name, weights in STRATEGIES.items():
        ledger = replay(prices, weights)
        if name == "Broad-60/40":
            ledger.loc[:"2019-03"].to_csv(OUT / "audit_ledger_first_3m.csv")
        opening = ledger.assets.shift(fill_value=INITIAL)
        for start, end in [(2019, 2026), (2019, 2022), (2023, 2026)]:
            part = ledger.loc[str(start) : str(end)]
            summary.append(
                dict(
                    strategy=name,
                    period=f"{start}-{end}",
                    **metrics(part, opening.loc[part.index[0]]),
                )
            )
        for year, part in ledger.groupby(ledger.index.year):
            m = metrics(part, opening.loc[part.index[0]])
            yearly.append(
                dict(strategy=name, year=year, total=m["total"], mdd=m["mdd"])
            )
    notes = (
        "Tencent HFQ common prices 2019-01-18 through 2026-11-27. Initial close purchase, "
        "then previous month-end sizing. HFQ prices used for lots and fills. Cash shortfalls "
        "reduce largest buy by one lot until affordable. Signed trade columns. "
        "252 sessions/year, zero risk-free rate, gross buys plus sells / prior equity, "
        "opening equity included in drawdown. Continuous holdings across periods."
    )
    (OUT / "summary.json").write_text(
        json.dumps(dict(notes=notes, summary=summary, yearly=yearly), indent=2),
        encoding="utf-8",
    )
    (OUT / "summary.md").write_text(
        "# B2 Broad v1.1\n\n"
        + notes
        + "\n\n"
        + pd.DataFrame(summary).to_markdown(index=False)
        + "\n\n"
        + pd.DataFrame(yearly).to_markdown(index=False)
        + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
