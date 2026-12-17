"""Historical peer ranking, offline. Run: python -m scripts.fund_dca_peer_replay"""

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from scripts.fund_dca_research import schedules

ROOT = Path(__file__).resolve().parents[1]
GROUPS = {
    "农业": "农业",
    "智能制造和装备": "智能制造|装备",
    "环保": "环保|生态环境|低碳环保",
    "电子信息与传媒": "电子信息|电子传媒|信息传媒|文化传媒|电子行业",
}


def returns(panel, window):
    buys, end = window
    ages = (end - buys).days.to_numpy()
    redemption = np.select([ages < 7, ages < 365], [0.015, 0.005], default=0)
    proceeds = panel.loc[end].to_numpy() / panel.loc[buys].to_numpy()
    return pd.Series(
        ((1 - redemption[:, None]) * proceeds / 1.0015).mean(axis=0) - 1,
        index=panel.columns,
    )


def rank(history, cutoff):
    start = cutoff - pd.DateOffset(years=3)
    history = history.loc[start:cutoff].dropna(axis=1, how="all")
    keep = []
    for code in history:
        s = history[code].dropna()
        if (
            (s.index[0] - start).days <= 14
            and (cutoff - s.index[-1]).days <= 10
            and s.index.to_series().diff().dt.days.max() <= 15
        ):
            keep.append(code)
    common = history[keep].dropna()
    if len(keep) < 4 or common.empty:
        return None
    windows = list(schedules(common.index, 104))
    if len(windows) < 6:
        return None
    observations = pd.DataFrame([returns(common, w) for w in windows])
    relative = observations.sub(observations.median(axis=1), axis=0)
    past_year = common.loc[cutoff - pd.DateOffset(years=1) :]
    momentum = past_year.iloc[-1] / past_year.iloc[0] - 1
    return (
        relative.median().sort_values(ascending=False, kind="stable"),
        momentum.nlargest(3),
        len(windows),
    )


def run():
    bond = pd.concat(
        [
            pd.read_csv(
                ROOT / f"data/research/etf_hfq_{period}/etf_hfq_close.csv",
                usecols=["date", "511010"],
                parse_dates=["date"],
            ).set_index("date")["511010"]
            for period in ("2019_2022", "2023_2026")
        ]
    )
    broad = (
        pd.read_csv(ROOT / "data/short_term/clean/510300.csv", parse_dates=["date"])
        .set_index("date")
        .close
    )
    pool = json.loads(
        (ROOT / "data/research/industry_fund_pool.json").read_text("utf8")
    )
    names = {c: n for sector in pool.values() for c, n in sector["fund_names"].items()}
    source = ROOT / "data/research/persistent_store/views/fund_nav_input"
    result = {
        "research_only": True,
        "inputs": {},
        "failures": {},
        "periods": [],
        "warnings": [
            "现存基金回溯分类，历史可申购性和清盘覆盖未核实",
            "每日公布涨跌幅连乘近似红利再投资，未逐笔核对分红和拆分",
            "统一申购费0.15%，赎回费按持有不足7天、365天、其余分别为1.5%、0.5%、0；低费率基线无法区分",
            "年度起点的两年结果重叠；2023年底为最近评估期，农业数据此前已分析",
        ],
    }
    for group, pattern in GROUPS.items():
        series = {}
        for code, name in sorted(names.items()):
            if not (
                re.search(pattern, name) and re.search("股票|混合", name)
            ) or re.search("指数|联接|持有|[CE]$", name):
                continue
            files = list(source.glob(f"fund.nav.{code}.*.csv"))
            if len(files) != 1:
                result["failures"][code] = f"snapshot count {len(files)}"
                continue
            df = pd.read_csv(
                files[0], index_col="date", parse_dates=["date"]
            ).sort_index()
            r = df.daily_return_pct / 100
            if df.index.has_duplicates or not np.isfinite(r).all() or (r <= -1).any():
                result["failures"][code] = "invalid returns or duplicate dates"
                continue
            series[code] = (1 + r).cumprod()
            result["inputs"][code] = [name, files[0].name]
        if not series:
            continue
        panel = pd.DataFrame(series).sort_index()
        for year in range(2018, 2024):
            cutoff = pd.Timestamp(year, 12, 31)
            ranking = rank(panel, cutoff)
            row = {"group": group, "year": year}
            result["periods"].append(row)
            if ranking is None:
                row["status"] = "可比基金或窗口不足"
                continue
            score, momentum, count = ranking
            row.update(
                scores=score.to_dict(),
                top=list(score.index[:3]),
                momentum=list(momentum.index),
                windows=count,
            )
            future = panel.loc[panel.index > cutoff, score.index]
            common = future.dropna()
            first = next(schedules(common.index, 104), None) if len(common) else None
            if (
                not first
                or (first[0][0] - cutoff).days > 14
                or common.loc[: first[1]].index.to_series().diff().dt.days.max() > 15
            ):
                row["status"] = "后续完整共同窗口不足"
                continue
            assert cutoff < first[0][0] < first[1]
            actual = returns(common, first)
            buys, end = first
            row["etf_comparisons"] = {}
            for code, prices in (("511010", bond), ("510300_unadjusted", broad)):
                needed = prices.reindex(buys.append(pd.DatetimeIndex([end])))
                row["etf_comparisons"][code] = (
                    float((prices[end] / prices.loc[buys]).mean() * 0.9995 / 1.0005 - 1)
                    if needed.notna().all() and (needed > 0).all()
                    else None
                )
            row.update(
                status="ok",
                start=str(first[0][0].date()),
                end=str(first[1].date()),
                outcomes=actual.to_dict(),
                selected_return=actual[row["top"]].mean(),
                median=actual.median(),
                momentum_return=actual[row["momentum"]].mean(),
            )
    return result


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, allow_nan=False, indent=2))
