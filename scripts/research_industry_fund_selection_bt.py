"""全行业 因子->基金池 选基回测 v1（研究级，严格 T+1 与 ETF 版同口径）。

机制：
- 双周调仓日 r 收盘出信号（f7/base/f1 截面 Top5，仅在"有基金池"的行业中选择）；
- NAV(r+1) 成交（信号 r -> 首笔收益从 ret[r+2] 起，同 ETF 版 rotation_nav_shift2）；
- 组合 = 选中行业等权，行业内基金等权；共享基金按行业重复计入（同 ETF 版去重口径）；
- 某行业当日无可用基金数据时跳过并重新等权（模拟真实可投性）。
基准 = 全市场基金池等权（2200 只）。
输出: results/research/industry_fund_selection_bt.json
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts.industry_factor_check import market_factors  # noqa: E402
from scripts.industry_factor_llm_check import llm_factors_wide  # noqa: E402
from scripts.industry_factor_mine import load_returns  # noqa: E402
from scripts.research_industry_rotation import rebalance_dates, stats  # noqa: E402
from scripts.research_industry_rotation_etf import load_nav_wide_acc  # noqa: E402

POOL_PATH = ROOT / "data" / "research" / "industry_fund_pool.json"
OUT_PATH = ROOT / "results" / "research" / "industry_fund_selection_bt.json"
K = 5
FREQ = "2W"


def pct_roll(s: pd.DataFrame, w: int = 252, minp: int = 60) -> pd.DataFrame:
    """滚动窗口分位（只用截至 t 的数据），逐列、dropna 后放回。"""
    out = s.copy()
    for col in s.columns:
        tmp = s[col].dropna()
        if len(tmp) < minp:
            out[col] = np.nan
            continue
        r = tmp.rolling(w, min_periods=minp).apply(lambda x: (x <= x[-1]).mean(), raw=True)
        out.loc[r.index, col] = r
    return out


def rc(*frames):
    """组合因子：各输入先做滚动分位，再等权平均（修复 v1 全样本 rank 泄漏）。"""
    out = None
    for fr in frames:
        r = pct_roll(fr)
        out = r if out is None else out.add(r, fill_value=0)
    return out / len(frames)


def by_year(port, bench):
    df = pd.concat([port.rename("p"), bench.rename("b")], axis=1).dropna()
    return {y: round(float((1 + g["p"]).prod() - 1), 4) for y, g in df.groupby(df.index.year)}


def rotation_fund_pool(fac, ind_ret, k, freq, investable):
    """信号 r -> NAV(r+1) 成交 -> 首笔 ret[r+2]；行业等权，池内基金等权。"""
    dates = fac.index.intersection(ind_ret.index)
    fac = fac.loc[dates]
    ind_ret = ind_ret.loc[dates]
    rb = rebalance_dates(dates, freq)
    idx = {d: i for i, d in enumerate(dates)}
    eff_from = {}
    for r in rb:
        i = idx[r]
        if i + 2 < len(dates):
            eff_from[r] = dates[i + 2]
    port_ret = pd.Series(np.nan, index=dates)
    selected: list[str] = []
    history = {}
    for d in dates:
        for r, e in eff_from.items():
            if e == d:
                row = fac.loc[r].dropna()
                row = row[row.index.isin(investable)]
                selected = list(row.nlargest(k).index) if len(row) >= k else list(row.index)
                history[str(r.date())] = {"signal": str(r.date()), "selected": selected,
                                          "n_available": int(len(row))}
        if selected:
            vals = ind_ret.loc[d, selected].dropna()
            if len(vals):
                port_ret.loc[d] = float(vals.mean())
    return port_ret, history


def main():
    pools = json.loads(POOL_PATH.read_text(encoding="utf-8"))
    pool_of = {c: pools[c]["funds"] for c in pools if pools[c]["funds"]}
    investable = sorted(pool_of)
    fund_union = sorted({c for cs in pool_of.values() for c in cs})
    print("有池行业: %d | 池基金: %d" % (len(investable), len(fund_union)))

    nav = load_nav_wide_acc(ROOT / "data" / "historical" / "nav", fund_union)
    ret = nav.pct_change(fill_method=None)
    ret = ret[ret.index >= "2023-01-01"]
    print("净值面板: %s .. %s x %d" % (ret.index.min().date(), ret.index.max().date(), ret.shape[1]))

    # 行业日收益 = 池内基金等权（按当日可用）
    ind_ret = pd.DataFrame({c: ret[list(pool_of[c])].mean(axis=1, skipna=True)
                            for c in investable}).sort_index()

    # 因子
    panels = llm_factors_wide(fill_zero=False)
    for kk in panels:
        panels[kk].index = pd.to_datetime(panels[kk].index)
    prices = load_returns()
    prices.index = pd.to_datetime(prices.index)
    rev60 = -market_factors(prices)["mom_60"]
    rev60.index = pd.to_datetime(rev60.index)
    bull = panels["bull_ratio_llm"]
    f7 = rc(rev60, bull)
    f1 = bull * np.log1p(panels["n_llm"].fillna(0))
    cands = {"base": bull, "f7": f7, "f1": f1}

    bench_mkt = ret.mean(axis=1, skipna=True)
    bench_pool = ind_ret.mean(axis=1, skipna=True)   # 72 行业池等权（对等基准，同 ETF 版池等权构造）
    out = {"meta": {"k": K, "freq": FREQ, "n_industries_investable": len(investable),
                    "n_funds": len(fund_union), "pool_path": str(POOL_PATH)}}

    def run_one(name, fac, keep_hist=False):
        p, hist = rotation_fund_pool(fac, ind_ret, K, FREQ, investable)
        st_m = stats(p, bench_mkt)
        st_p = stats(p, bench_pool)
        yy_m = by_year(p, bench_mkt)
        yy_p = by_year(p, bench_pool)
        rec = {"stats_vs_market": st_m, "stats_vs_poolbench": st_p,
               "by_year_vs_market": yy_m, "by_year_vs_poolbench": yy_p,
               "n_rebalance": len(hist)}
        if keep_hist:
            rec["f7_history"] = hist
        out[name] = rec
        print("%-10s 年化=%7.4f 基准=%.4f/%.4f 超额=%+.4f Sharpe=%6.3f 回撤=%7.4f | 2023=%+.4f 2024=%+.4f 2025=%+.4f 2026=%+.4f | 调仓=%d" % (
            name, st_p["port"]["ann"], st_m["bench"]["ann"], st_p["bench"]["ann"],
            st_p["excess_ann"], st_p["port"]["sharpe"], st_p["port"]["max_dd"],
            yy_p.get(2023, float("nan")), yy_p.get(2024, float("nan")),
            yy_p.get(2025, float("nan")), yy_p.get(2026, float("nan")), len(hist)))
        return p

    print("\n=== 基金池选基 双周 Top%d（NAV(r+1) 成交，首笔 r+2；基准=72 行业池等权）===" % K)
    for name, fac in cands.items():
        if name in ("f7", "f1"):
            continue
        run_one(name, fac)
    p7 = run_one("f7", f7, keep_hist=True)
    p1 = run_one("f1", f1)
    port_split = (p7.fillna(0) + p1.fillna(0)) / 2
    port_split[p7.isna() & p1.isna()] = np.nan
    st_m = stats(port_split, bench_mkt)
    st_p = stats(port_split, bench_pool)
    yy_p = by_year(port_split, bench_pool)
    out["f7x1_split"] = {"stats_vs_market": st_m, "stats_vs_poolbench": st_p,
                         "by_year_vs_market": by_year(port_split, bench_mkt),
                         "by_year_vs_poolbench": yy_p}
    print("%-10s 年化=%7.4f 基准=%.4f/%.4f 超额=%+.4f Sharpe=%6.3f 回撤=%7.4f | 2023=%+.4f 2024=%+.4f 2025=%+.4f 2026=%+.4f" % (
        "f7x1_split", st_p["port"]["ann"], st_m["bench"]["ann"], st_p["bench"]["ann"],
        st_p["excess_ann"], st_p["port"]["sharpe"], st_p["port"]["max_dd"],
        yy_p.get(2023, float("nan")), yy_p.get(2024, float("nan")),
        yy_p.get(2025, float("nan")), yy_p.get(2026, float("nan"))))
    out["bench"] = {
        "market_pool_ann": round(float(stats(bench_mkt, bench_mkt)["port"]["ann"]), 4),
        "pool_bench_ann": round(float(stats(bench_pool, bench_pool)["port"]["ann"]), 4),
        "market_pool_by_year": by_year(bench_mkt, bench_mkt),
        "pool_bench_by_year": by_year(bench_pool, bench_pool),
    }

    # 与 ETF 版对比（v2 池）
    etf_ref = json.loads((ROOT / "results/research/industry_rotation_etf_pool_v2.json").read_text(encoding="utf-8"))
    print("\n=== 对照：ETF 版（67 行业/43 ETF，同口径）===")
    for name in ["base", "f7", "f1", "f7x1_split"]:
        e = etf_ref.get(name, {})
        st = e.get("stats", {})
        yy = e.get("by_year", {})
        yyi = {int(k): v for k, v in yy.items()}
        print("%-10s 年化=%7.4f 超额=%7.4f Sharpe=%6.3f 回撤=%7.4f | 2023=%+.4f 2024=%+.4f 2025=%+.4f 2026=%+.4f" % (
            name, st.get("port", {}).get("ann", float("nan")), st.get("excess_ann", float("nan")),
            st.get("port", {}).get("sharpe", float("nan")), st.get("port", {}).get("max_dd", float("nan")),
            yyi.get(2023, float("nan")), yyi.get(2024, float("nan")), yyi.get(2025, float("nan")),
            yyi.get(2026, float("nan"))))
    out["etf_v2_ref"] = {name: etf_ref.get(name, {}) for name in ["base", "f7", "f1", "f7x1_split"]}

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n已保存 -> %s" % OUT_PATH)


if __name__ == "__main__":
    main()
