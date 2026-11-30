"""行业 L3 语义因子 轮动回测 v1（指数级，研究用途）。

每月最后一个交易日按因子截面 TopK 行业等权持有（调仓日重平衡），
基准 = 全行业等权；评估 2023-01.. 的收益/波动/回撤/超额。

用法: python scripts/research_industry_rotation.py
输出: results/research/industry_rotation_index.json
      results/research/industry_rotation_index_curve.csv
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts.industry_factor_llm_check import llm_factors_wide  # noqa: E402
from scripts.industry_factor_mine import load_returns  # noqa: E402

OUT_JSON = ROOT / "results" / "research" / "industry_rotation_index.json"
OUT_CSV = ROOT / "results" / "research" / "industry_rotation_index_curve.csv"
FACTOR_COLS = ("bull_ratio_llm", "net_signal")
TOPK_LIST = (5, 10)


def daily_returns(prices: pd.DataFrame) -> pd.DataFrame:
    return prices.pct_change(fill_method=None)


def rebalance_dates(dates: pd.DatetimeIndex, freq: str) -> list[pd.Timestamp]:
    """月度/双周调仓日（每段最后一个有数据日）。"""
    s = pd.Series(dates)
    if freq == "M":
        grp = s.groupby([s.dt.year, s.dt.month])
        return [g.iloc[-1] for _, g in grp]
    if freq == "2W":
        first = s.iloc[0]
        out, cur = [], first
        for d in s:
            if (d - cur).days >= 14:
                out.append(prev)
                cur = prev
            prev = d
        out.append(prev)
        return out
    raise ValueError(freq)


def rotation_nav(fac: pd.DataFrame, ret: pd.DataFrame, k: int, freq: str):
    """返回组合日收益 Series。调仓日选 TopK（因子有值行业），持有期等权。"""
    fac = fac.copy()
    fac.index = pd.to_datetime(fac.index)
    dates = fac.index.intersection(ret.index)
    fac = fac.loc[dates]
    ret = ret.loc[dates]
    rb = rebalance_dates(dates, freq)
    selected: list[str] = []
    port_ret = pd.Series(np.nan, index=dates)
    for d in dates:
        if d in rb:
            row = fac.loc[d].dropna()
            if len(row) >= k:
                selected = list(row.nlargest(k).index)
            else:
                selected = list(row.index)
        if selected:
            port_ret.loc[d] = ret.loc[d, selected].mean(skipna=True)
    return port_ret, rb


def stats(nav: pd.Series, benchmark: pd.Series) -> dict:
    df = pd.concat([nav.rename("port"), benchmark.rename("bench")], axis=1).dropna()
    if len(df) < 60:
        return {}
    rp, rb = df["port"], df["bench"]
    years = len(df) / 244
    def metrics(s):
        cum = (1 + s).prod() - 1
        ann = (1 + cum) ** (1 / years) - 1
        vol = s.std() * np.sqrt(244)
        sharpe = ann / vol if vol > 0 else float("nan")
        nav = (1 + s).cumprod()
        dd = float((nav.cummax() - nav).max())  # 真实净值回撤（cumprod），修正自算术累加近似
        return cum, ann, vol, sharpe, dd
    pc, pa, pv, ps, pdd = metrics(rp)
    bc, ba, bv, bs, bdd = metrics(rb)
    diff = rp - rb
    return {
        "n_days": int(len(df)),
        "port": {"cum": round(float(pc), 4), "ann": round(float(pa), 4),
                 "vol": round(float(pv), 4), "sharpe": round(float(ps), 3),
                 "max_dd": round(float(pdd), 4)},
        "bench": {"cum": round(float(bc), 4), "ann": round(float(ba), 4),
                  "vol": round(float(bv), 4), "sharpe": round(float(bs), 3),
                  "max_dd": round(float(bdd), 4)},
        "excess_ann": round(float(pa - ba), 4),
        "win_rate": round(float((diff > 0).mean()), 3),
        "hit_ratio_20d": round(float((diff.rolling(20).mean() > 0).mean()), 3),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--freq", default="M", choices=["M", "2W"])
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    prices = load_returns()
    prices.index = pd.to_datetime(prices.index)
    ret = daily_returns(prices)
    panels = llm_factors_wide(fill_zero=False)
    print("行情: %d 天 x %d 行业 | 因子天数: %d" % (
        ret.shape[0], ret.shape[1], len(panels["bull_ratio_llm"])))

    bench = ret.mean(axis=1, skipna=True)
    results, curves = {}, {}
    print("\n%-16s %4s %8s %8s %7s %8s %8s %6s" % (
        "因子", "K", "年化", "基准年化", "Sharpe", "超额", "最大回撤", "胜率"))
    for col in FACTOR_COLS:
        fac = panels[col]
        for k in TOPK_LIST:
            port, rb = rotation_nav(fac, ret, k, args.freq)
            st = stats(port, bench)
            results[f"{col}_top{k}"] = {"freq": args.freq, "k": k, **st,
                                        "rebalance_dates": [d.date().isoformat() for d in rb]}
            curves[f"{col}_top{k}"] = pd.concat([port.rename("port"), bench.rename("bench")], axis=1)
            print("%-16s %4d %8.4f %8.4f %7.3f %8.4f %8.4f %6.0f%%" % (
                col, k, st.get("port", {}).get("ann", float("nan")),
                st.get("bench", {}).get("ann", float("nan")),
                st.get("port", {}).get("sharpe", float("nan")),
                st.get("excess_ann", float("nan")),
                st.get("port", {}).get("max_dd", float("nan")),
                st.get("win_rate", float("nan")) * 100))

    out = Path(args.out) if args.out else OUT_JSON
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    curve = pd.concat(curves, axis=1)
    curve.to_csv(OUT_CSV)
    print("\n已保存 -> %s, %s" % (out, OUT_CSV))


if __name__ == "__main__":
    main()