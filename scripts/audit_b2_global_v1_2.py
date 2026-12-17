"""Run from repository root: python -m scripts.audit_b2_global_v1_2 [--offline]."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
import math
from pathlib import Path
import re

from bs4 import BeautifulSoup
import numpy as np
import pandas as pd
import requests

from scripts.backtest_b2_broad_v1_1 import DATA, replay, metrics

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "reports/b2_global_v1_2"
RAW = OUT / "raw"
STORE = ROOT / "data/research/etf_global_hfq_2019_2026"
STRATS = {
    "Baseline": [0.2, 0.2, 0.2, 0.4, 0, 0],
    "G": [0.15, 0.15, 0.15, 0.4, 0.15, 0],
    "S": [0.15, 0.15, 0.15, 0.4, 0, 0.15],
    "GS": [0.1, 0.1, 0.1, 0.4, 0.15, 0.15],
}
FUNDS = [
    "000216",
    "000218",
    "000307",
    "002610",
    "050025",
    "017028",
    "017641",
    "018064",
    "161125",
]


def fetch(url, name, offline):
    f = RAW / name
    if not offline:
        response = requests.get(url, timeout=(8, 25))
        response.raise_for_status()
        f.write_bytes(response.content)
    return f.read_text("utf-8-sig")


def history(code, year, offline):
    end = min(f"{year}-12-31", "2026-11-27")
    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh{code},day,{year}-01-01,{end},640,hfq"
    d = json.loads(fetch(url, f"{code}-{year}.json", offline))["data"]["sh" + code]
    rows = d["hfqday"]
    assert rows and all(r[0].startswith(str(year)) for r in rows)
    return pd.Series(
        [float(r[2]) for r in rows],
        index=pd.to_datetime([r[0] for r in rows]),
        name=code,
    )


def prices(offline):
    old = pd.read_csv(DATA, index_col=0, parse_dates=True)
    with ThreadPoolExecutor(4) as pool:
        parts = list(
            pool.map(
                lambda a: history(*a, offline),
                [(c, y) for c in ["518880", "513500"] for y in range(2019, 2027)],
            )
        )
    new = pd.concat([pd.concat(parts[:8]), pd.concat(parts[8:])], axis=1)
    STORE.mkdir(exist_ok=True, parents=True)
    new.to_csv(STORE / "new_close.csv", index_label="date")
    panel = old.join(new)
    if pd.isna(panel.at["2022-03-29", "513500"]):
        panel.at["2022-03-29", "513500"] = panel.at["2022-03-28", "513500"]
    assert panel.index.is_unique and panel.notna().all().all(), panel[
        panel.isna().any(axis=1)
    ]
    assert (panel > 0).all().all() and len(panel) == 1905
    panel.to_csv(STORE / "close.csv")
    return panel


def block_nav(p, w, cost):
    """Size once per quarter and mark the entire following block by matrix product."""
    q = p.index.to_period("Q")
    starts = np.r_[0, np.flatnonzero(q[1:] != q[:-1]) + 1, len(p)]
    balance = 100000.0
    held = np.zeros(len(w), dtype=int)
    values = []
    for a, b in zip(starts[:-1], starts[1:]):
        prev = p.iloc[max(0, a - 1)].to_numpy()
        fill = p.iloc[a].to_numpy()
        target = (
            np.floor((balance + held @ prev) * np.array(w) / prev / 100).astype(int)
            * 100
        )
        sells = np.maximum(held - target, 0)
        available = balance + sells @ fill * (1 - cost)
        buy = np.maximum(target - held, 0)
        while buy @ fill * (1 + cost) > available + 1e-9:
            buy[np.argmax(buy * fill)] -= 100
        balance = available - buy @ fill * (1 + cost)
        held += buy - sells
        values.extend(balance + p.iloc[a:b].to_numpy() @ held)
    return np.asarray(values) / 100000


def experiment(p):
    results = []
    for name, w in STRATS.items():
        for cost in [0.0005, 0.0015, 0.003]:
            ledger = replay(p, w, cost=cost, rule="quarterly")
            error = max(abs(block_nav(p, w, cost) - ledger.assets / 100000))
            assert error < 1e-12
            for period, a, b in [
                ("全期", 2019, 2026),
                ("前段", 2019, 2022),
                ("后段", 2023, 2026),
            ]:
                part = ledger.loc[str(a) : str(b)]
                first = p.index.get_loc(part.index[0])
                opening = ledger.assets.iloc[first - 1] if first else 100000
                m = metrics(part, opening)
                v = np.r_[opening, part.assets]
                dd = v / np.maximum.accumulate(v) - 1
                bottom = int(dd.argmin())
                peak = max(np.flatnonzero(v[: bottom + 1] == v[: bottom + 1].max()))
                recovered = np.flatnonzero(v[bottom:] >= v[peak])
                results.append(
                    dict(
                        strategy=name,
                        cost=cost,
                        period=period,
                        total=m["total"],
                        annual=m["annual"],
                        vol=np.std(v[1:] / v[:-1] - 1, ddof=1) * np.sqrt(252),
                        sharpe=m["sharpe"],
                        mdd=m["mdd"],
                        calmar=m["calmar"],
                        trough_to_recovery=int(recovered[0])
                        if len(recovered)
                        else "未修复",
                        cross_error=error,
                    )
                )
    return pd.DataFrame(results)


def fee_at(rows, days):
    for label, rate in rows:
        cond = re.findall(r"(大于等于|小于等于|小于|大于)(\d+)(天|年|月)", label)
        if cond and all(
            {
                "大于等于": days >= n,
                "小于等于": days <= n,
                "小于": days < n,
                "大于": days > n,
            }[op]
            for op, n in [
                (op, int(n) * {"天": 1, "年": 365, "月": 30}[u]) for op, n, u in cond
            ]
        ):
            return rate
    return "N/A"


def profile(code, names, offline):
    def soup(kind):
        return BeautifulSoup(
            fetch(
                f"https://fundf10.eastmoney.com/{kind}_{code}.html",
                f"{kind}_{code}.html",
                offline,
            ),
            "html.parser",
        )

    info, fee = soup("jbgk"), soup("jjfl")
    fields = {
        th.get_text(strip=True): th.find_next_sibling("td").get_text(" ", strip=True)
        for th in info.select("th")
        if th.find_next_sibling("td")
    }
    assert code in fields["基金代码"]
    tables = [
        [
            [td.get_text(" ", strip=True) for td in tr.select("th,td")]
            for tr in t.select("tr")
        ]
        for t in fee.select("table")[1:]
    ]
    pairs = {
        row[i]: row[i + 1]
        for table in tables
        for row in table
        for i in range(0, len(row) - 1, 2)
    }
    size = fields["净资产规模"].split("份额规模")[0].strip()
    match = re.search(r"([\d,.]+)亿元", size)
    assets = float(match[1].replace(",", "")) if match else None
    buy = next(
        (
            t[1][-1]
            for t in tables
            if "天天基金优惠费率" in "".join(t[0]) and "适用金额" in t[0]
        ),
        "N/A",
    )
    tiers = next((t[1:] for t in tables if t[0] == ["适用期限", "赎回费率"]), [])
    status = pairs.get("申购状态", "N/A")
    limit = pairs.get("日累计申购限额", "N/A")
    amount = re.fullmatch(r"([\d,.]+)([万亿]?)元", limit)
    days = "N/A"
    if "暂停" in status:
        days = "暂停，无法建仓"
    elif status in ["开放申购", "限大额", "限制大额申购", "限大额申购"]:
        if limit == "无限额":
            days = 1
        elif amount:
            cap = (
                float(amount[1].replace(",", ""))
                * {"": 1, "万": 10000, "亿": 100000000}[amount[2]]
            )
            if cap > 0:
                days = math.ceil(1500 / cap)
    return dict(
        code=code,
        name=names[code],
        mg=fields.get("管理费率", "N/A").split("（")[0],
        custody=fields.get("托管费率", "N/A").split("（")[0],
        size=size,
        eligible_size=assets is not None and assets >= 2,
        buy=buy,
        redeem="/".join(fee_at(tiers, d) for d in [7, 30, 90, 365]),
        tiers=tiers,
        status=status,
        cap=limit,
        confirm=pairs.get("买入确认日", "N/A"),
        sell_confirm=pairs.get("卖出确认日", "N/A"),
        arrival=pairs.get("赎回到账日", "N/A"),
        days=days,
    )


def tracking(p, offline):
    code = "050025"
    js = fetch(
        f"https://fund.eastmoney.com/pingzhongdata/{code}.js", "nav_050025.js", offline
    )
    arr = json.loads(re.search(r"Data_netWorthTrend\s*=\s*(\[.*?\]);", js)[1])
    d = pd.DataFrame(arr)
    dates = (
        pd.to_datetime(d.x, unit="ms", utc=True)
        .dt.tz_convert("Asia/Shanghai")
        .dt.tz_localize(None)
        .dt.normalize()
    )
    r = d.y.pct_change()
    events = d.unitMoney.fillna("").ne("")
    r.loc[events] = d.loc[events, "equityReturn"] / 100
    nav = pd.Series((1 + r.fillna(0)).cumprod().to_numpy(), index=dates, name=code)
    pair = pd.concat([p["513500"], nav], axis=1, join="inner").dropna()
    assert pair.index.is_unique and len(pair) > 1000 and (pair > 0).all().all()
    pair.to_csv(STORE / "sp500_tracking.csv")
    annual = (pair.iloc[-1] / pair.iloc[0]) ** (
        365.25 / (pair.index[-1] - pair.index[0]).days
    ) - 1
    return dict(
        start=str(pair.index[0].date()),
        end=str(pair.index[-1].date()),
        n=len(pair),
        etf=annual.iloc[0],
        feeder=annual.iloc[1],
        difference=annual.iloc[0] - annual.iloc[1],
        corr=pair.pct_change().corr().iloc[0, 1],
    )


def main(offline):
    RAW.mkdir(parents=True, exist_ok=True)
    p = prices(offline)
    corr = p.pct_change().dropna().corr()
    assert np.allclose(np.diag(corr), 1)
    m = experiment(p)
    t = tracking(p, offline)
    js = fetch(
        "https://fund.eastmoney.com/js/fundcode_search.js", "universe.js", offline
    )
    names = {r[0]: r[2] for r in json.loads(js.split("=", 1)[1].strip().rstrip(";"))}
    with ThreadPoolExecutor(3) as pool:
        funds = list(pool.map(lambda c: profile(c, names, offline), FUNDS))
    f = pd.DataFrame(funds)
    stamp = datetime.fromtimestamp((RAW / "universe.js").stat().st_mtime).isoformat(
        timespec="seconds"
    )
    note = "样本2019-01-18至2026-11-27。初始10万元、100份整手，资产按后复权价格计量。分段继承原持仓；波动与收益按252交易日年化。修复天数为最大回撤谷底到前高的交易日数。限购为天天基金渠道快照，建仓天数为状态和额度保持不变时所需可申购日。赎回费依次为持满7/30/90/365天。卖出确认不代表到账。"
    note += " 2022-03-29 标普ETF拆分停牌，当日按前收估值，无季度交易。独立引擎在季度边界单独计算现金与整手数量，区间内矩阵估值。收益指标使用比例。"
    available = [
        row
        for row in funds[4:]
        if row["eligible_size"] and isinstance(row["days"], int)
    ]
    picks = {
        "gold": "000216"
        if funds[0]["eligible_size"] and funds[0]["days"] == 1
        else "N/A",
        "sp500": min(available, key=lambda row: row["days"])["code"]
        if available
        else "N/A",
    }
    assert len(m) == 36 and abs(m.iloc[0]["total"] - 0.624724) < 0.000001
    data = dict(
        picks=picks,
        snapshot=stamp,
        notes=note,
        correlation=corr.to_dict(),
        metrics=m.to_dict("records"),
        premium_proxy=t,
        funds=funds,
    )
    (OUT / "global_extension_audit.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8"
    )
    text = (
        "# B2 跨资产研究\n\n"
        + stamp
        + "\n\n"
        + note
        + "\n\n"
        + corr.to_markdown(floatfmt=".4f")
        + "\n\n"
        + m.to_markdown(index=False, floatfmt=".6g")
        + "\n\n"
        + pd.DataFrame([t]).to_markdown(index=False)
        + "\n\n联接净值与场内价格的年化差包含费用、现金仓位、定价时差与溢价变化，无法单独识别溢价。\n\n"
        + f.drop(columns="tiers")
        .to_markdown(index=False, disable_numparse=True)
        .replace(" |\xa0", " / ")
    )
    text += (
        "\n\n首选按黄金原ETF联接可申购、QDII满足规模门槛后可完成申购所需天数较少筛选。黄金 "
        + picks["gold"]
        + "；标普 "
        + picks["sp500"]
        + "。限购状态先于页面额度判定。\n"
    )
    (OUT / "global_extension_audit.md").write_text(text + "\n", encoding="utf8")
    print(
        corr.round(3),
        m[m.cost == 0.0005].to_string(index=False),
        t,
        f.drop(columns="tiers").to_string(index=False),
        sep="\n",
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true")
    main(ap.parse_args().offline)
