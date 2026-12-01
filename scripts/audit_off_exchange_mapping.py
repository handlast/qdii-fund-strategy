"""Run with --refresh for live sources; default replays saved source responses."""

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "reports/b2_broad_v1_1"
RAW = OUT / "off_exchange_sources"
CLOSE = ROOT / "data/research/etf_broad_hfq_2019_2026/close.csv"
GROUPS = {
    "510300": "460300 000051 110020 160706 270010",
    "510500": "160119 000008 001052 007028 162711",
    "512890": "007466 020602 021482 021707",
    "511010": "003358 003376 006961 007228 008054",
}
DIRECT = {"460300", "160119", "007466"}
NA = "N/A"


def fetch(url, filename, refresh):
    path = RAW / filename
    if refresh or not path.exists():
        r = requests.get(url, timeout=(6, 25))
        r.raise_for_status()
        path.write_bytes(r.content)
    return path.read_text(encoding="utf-8-sig")


def number(text):
    match = re.search(r"([\d.]+)%", text)
    return float(match[1]) if match else None


def horizon(text):
    if text in ("不限", "全部"):
        return 0, np.inf
    bounds = [
        int(n) * {"天": 1, "日": 1, "月": 30, "年": 365}[u]
        for n, u in re.findall(r"(\d+)(天|日|月|年)", text)
    ]
    if len(bounds) == 2:
        return bounds[0], bounds[1] + int("小于等于" in text)
    if len(bounds) == 1:
        return (
            (bounds[0], np.inf)
            if "大于等于" in text
            else (0, bounds[0] + int("小于等于" in text))
            if "小于" in text
            else (None, None)
        )
    return None, None


def redeem(tiers, days):
    rates = [
        number(rate)
        for label, rate in tiers
        if (b := horizon(label))[0] is not None and b[0] <= days < b[1]
    ]
    return rates[0] if len(rates) == 1 else None


def profile(etf, code, name, refresh):
    pages = {}
    for kind in ["jbgk", "jjfl"]:
        url = f"https://fundf10.eastmoney.com/{kind}_{code}.html"
        pages[kind] = BeautifulSoup(
            fetch(url, f"{kind}_{code}.html", refresh), "html.parser"
        )
    info, fee = pages.values()
    fields = {
        th.get_text(strip=True): th.find_next_sibling("td").get_text(" ", strip=True)
        for th in info.select("th")
        if th.find_next_sibling("td")
    }
    assert code in fields["基金代码"] and name.endswith("A")
    size = fields.get("净资产规模", "")
    match = re.search(r"([\d,.]+)亿元", size)
    assets = float(match[1].replace(",", "")) if match else None
    tiers = []
    purchase = None
    for t in fee.select("table"):
        rows = [
            [cell.get_text(" ", strip=True) for cell in tr.select("th,td")]
            for tr in t.select("tr")
        ]
        if not rows:
            continue
        if rows[0] == ["适用期限", "赎回费率"]:
            tiers = [row for row in rows[1:] if len(row) == 2]
        if (
            "天天基金优惠费率" in " ".join(rows[0])
            and "适用金额" in rows[0]
            and "小于" in rows[1][0]
        ):
            purchase = number(rows[1][-1].split("|")[-1])
    mg, cu = [number(fields.get(key, "")) for key in ["管理费率", "托管费率"]]
    h = info.find(string=lambda t: t and t.strip() == "投资范围")
    scope = h.parent.parent.parent.get_text(" ", strip=True) if h else ""
    bond_ok = etf != "511010" or (
        "指数型-固收" in fields.get("基金类型", "")
        and "国开" in fields.get("跟踪标的", "")
        and "投资范围" in scope
        and not re.search("可转债|混合债", name)
    )
    fee_ok = (
        mg is not None
        and cu is not None
        and ((mg == 0.15 and cu == 0.05) if etf != "511010" else mg + cu <= 0.2500001)
    )
    flags = []
    if not bond_ok:
        flags.append("投资范围待核")
    if not fee_ok:
        flags.append("费率未达优选档")
    if assets is None or assets < 2:
        flags.append("规模不足或缺失")
    if redeem(tiers, 90) is None or purchase is None:
        flags.append("交易费率缺失")
    return dict(
        etf=etf,
        code=code,
        name=name,
        mg=mg,
        cu=cu,
        size=assets,
        scale_disclosure=size,
        index=fields.get("跟踪标的", NA),
        scope=scope,
        buy=purchase,
        tiers=tiers,
        r90=redeem(tiers, 90),
        flags=flags,
    )


def nav(code, refresh):
    js = fetch(
        f"https://fund.eastmoney.com/pingzhongdata/{code}.js", f"nav_{code}.js", refresh
    )
    assert re.search(r'fS_code\s*=\s*"' + code + '"', js)
    arr = json.loads(re.search(r"Data_netWorthTrend\s*=\s*(\[.*?\]);", js)[1])
    d = pd.DataFrame(arr)
    dates = (
        pd.to_datetime(d.x, unit="ms", utc=True)
        .dt.tz_convert("Asia/Shanghai")
        .dt.tz_localize(None)
        .dt.normalize()
    )
    # Reinvest cash distributions at ex-date NAV; vendor growth handles unit splits.
    growth = d.y.pct_change(fill_method=None)
    for i in d.index[d.unitMoney.fillna("").astype(str).ne("")]:
        event = str(d.at[i, "unitMoney"])
        div = re.search(r"分红\s*([\d.]+)", event)
        if div and i:
            growth.at[i] = (d.at[i, "y"] + float(div[1])) / d.at[i - 1, "y"] - 1
        elif i and any(marker in event for marker in ("折算", "分红", "拆分")):
            growth.at[i] = float(d.at[i, "equityReturn"]) / 100
        elif i:
            raise ValueError((code, event))
    series = pd.Series(
        (1 + growth.fillna(0)).cumprod().to_numpy(), index=dates, name=code
    )
    assert (
        series.index.is_unique
        and series.index.is_monotonic_increasing
        and (series > 0).all()
    )
    return series


def annual(series):
    return (series.iloc[-1] / series.iloc[0]) ** (
        365.25 / (series.index[-1] - series.index[0]).days
    ) - 1


def portfolio(panel, products):
    cash = 10000.0
    lots = [[] for _ in range(4)]
    history = []
    last = None
    for date, row in panel.iterrows():
        prices = row.to_numpy()
        shares = np.array([sum(q for _, q in book) for book in lots])
        equity = cash + shares @ prices
        if last is None or date.to_period("Q") != last.to_period("Q"):
            # Freeze order sizes at prior close, first subscription at inception.
            ref = prices if last is None else panel.loc[last].to_numpy()
            target = (cash + shares @ ref) * np.array([0.2, 0.2, 0.2, 0.4]) / ref
            difference = target - shares
            for j, delta in enumerate(difference):
                left = max(0, -delta)
                while left > 1e-10:
                    opened, q = lots[j][0]
                    take = min(q, left)
                    fee = (
                        redeem(products[j]["tiers"], (date - opened).days) / 100
                        if products
                        else 0.0005
                    )
                    cash += take * prices[j] * (1 - fee)
                    left -= take
                    if take == q:
                        lots[j].pop(0)
                    else:
                        lots[j][0] = (opened, q - take)
            buys = np.maximum(difference, 0)
            costs = prices * (
                1
                + np.array(
                    [p["buy"] / 100 for p in products] if products else [0.0005] * 4
                )
            )
            amount = buys @ costs
            if amount:
                buys *= min(1, cash / amount)
            cash -= buys @ costs
            for j, q in enumerate(buys):
                if q:
                    lots[j].append((date, q))
            equity = cash + sum(
                sum(q for _, q in book) * p for book, p in zip(lots, prices)
            )
        assert cash >= -1e-7 and equity > 0
        history.append(equity)
        last = date
    s = pd.Series(history, index=panel.index)
    r = np.diff(np.r_[10000, history]) / np.r_[10000, history[:-1]]
    return dict(
        total=s.iloc[-1] / 10000 - 1,
        annual=(s.iloc[-1] / 10000) ** (365.25 / (s.index[-1] - s.index[0]).days) - 1,
        sharpe=r.mean() / r.std(ddof=1) * np.sqrt(252),
        mdd=min(
            np.r_[10000, history] / np.maximum.accumulate(np.r_[10000, history]) - 1
        ),
    )


def main(refresh):
    RAW.mkdir(parents=True, exist_ok=True)
    js = fetch(
        "https://fund.eastmoney.com/js/fundcode_search.js", "universe.js", refresh
    )
    universe = {r[0]: r[2] for r in json.loads(js.split("=", 1)[1].strip().rstrip(";"))}
    tasks = [
        (e, c, universe[c], refresh)
        for e, codes in GROUPS.items()
        for c in codes.split()
    ]
    with ThreadPoolExecutor(4) as pool:
        candidates = list(pool.map(lambda a: profile(*a), tasks))
    close = pd.read_csv(CLOSE, index_col=0, parse_dates=True)
    assert (
        close.index.is_unique and close.notna().all().all() and (close > 0).all().all()
    )
    tracked = []
    tops = []
    histories = []
    for e in GROUPS:
        ranked = sorted(
            (p for p in candidates if p["etf"] == e and not p["flags"]),
            key=lambda p: (p["code"] not in DIRECT, p["r90"], -p["size"]),
        )
        for i, p in enumerate(ranked[:2]):
            s = nav(p["code"], refresh)
            pair = pd.concat([s, close[e]], axis=1, join="inner").dropna()
            r = pair.pct_change().dropna()
            tracked.append(
                dict(
                    etf=e,
                    rank=i + 1,
                    code=p["code"],
                    start=str(pair.index[0].date()),
                    end=str(pair.index[-1].date()),
                    n=len(pair),
                    corr=r.iloc[:, 0].corr(r.iloc[:, 1]),
                    td=annual(pair.iloc[:, 0]) - annual(pair.iloc[:, 1]),
                    te=(r.iloc[:, 0] - r.iloc[:, 1]).std() * np.sqrt(252),
                )
            )
            if i == 0:
                tops.append(p)
                histories.append(s)
    comparison = {}
    selected = {r["code"] for r in tracked}
    for p in candidates:
        if p["code"] in selected:
            assert all(redeem(p["tiers"], day) is not None for day in range(731))
    assert all(-1 <= r["corr"] <= 1 and r["te"] >= 0 for r in tracked)
    if len(tops) == 4:
        panel = pd.concat([*histories, close], axis=1, join="inner").dropna()
        comparison = dict(
            start=str(panel.index[0].date()),
            end=str(panel.index[-1].date()),
            n=len(panel),
            off=portfolio(panel.iloc[:, :4], tops),
            etf=portfolio(panel[list(GROUPS)], None),
        )
    notes = "当前份额规模和前端天天基金小额优惠费率回放全历史，非历史可买性或历史费率审计。按净值分红再投，按持有日数先进先出计赎回费。期末按市值，未清仓。假设赎回款可同日调配，忽略到账时差。ETF 单边万五。四资产等口径无整手。跟踪差是两条曲线实际日历年化收益之差，跟踪误差为共同观测间收益差样本标准差乘√252。国开债与国债ETF属替代暴露。"
    report = dict(
        notes=notes,
        candidates=candidates,
        tracking=tracked,
        portfolio=comparison,
        sources={
            "profiles": "https://fundf10.eastmoney.com/jbgk_{code}.html",
            "rates": "https://fundf10.eastmoney.com/jjfl_{code}.html",
            "nav": "https://fund.eastmoney.com/pingzhongdata/{code}.js",
            "raw": "off_exchange_sources/",
        },
    )
    (OUT / "off_exchange_mapping.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2).replace(": null", ': "N/A"'),
        encoding="utf8",
    )
    rows = []
    for p in candidates:
        rows.append(
            [
                p["etf"],
                p["code"],
                p["name"],
                p["index"],
                p["mg"],
                p["cu"],
                p["scale_disclosure"],
                p["buy"],
                p["r90"],
                "；".join(" ".join(t) for t in p["tiers"]) or NA,
                "；".join(p["flags"]) or "通过",
            ]
        )
    tables = [
        pd.DataFrame(
            rows,
            columns="场内 代码 名称 标的 管理% 托管% 份额规模 申购% 90天% 赎回全阶梯 筛选".split(),
        ),
        pd.DataFrame(tracked),
    ]
    body = (
        "# 场外映射审计\n\n"
        + notes
        + "\n\n优先原ETF联接，其次90天赎回费较低、A份额规模较大。表内保留原始分段；同一区间可能跨多个费档。\n\n"
        + "\n\n".join(
            t.fillna(NA).to_markdown(index=False, disable_numparse=True) for t in tables
        )
        + "\n\n"
        + (
            f"组合共同区间 {comparison['start']} 至 {comparison['end']}，{comparison['n']} 个估值日。\n\n"
            + pd.DataFrame({k: comparison[k] for k in ("off", "etf")}).T.to_markdown()
            if comparison
            else "组合 N/A"
        )
    )
    (OUT / "off_exchange_mapping.md").write_text(body + "\n", encoding="utf8")
    print(pd.DataFrame(tracked).to_string(index=False), comparison)
    print([(p["code"], p["mg"], p["cu"], p["size"], p["r90"]) for p in tops])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", action="store_true")
    main(parser.parse_args().refresh)
