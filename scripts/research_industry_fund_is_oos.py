"""基金池选基 样本内/样本外（IS/OOS）分离验证 v2（研究级，审查修复版）。

方法论约束（用户要求：测试与样本分开）：
- 数据起点 DATA_START=2023-04-04（rev60 需 60 日价格预热，全行业首个有值日），
  全脚本从 DATA_START 连续运行同一调仓日历，评估按窗口切片（修复 v1 中 OOS 独立
  起点导致 2W 调仓日历偏移的问题）；
- IS = DATA_START .. 2024-06-30：候选因子 × TopK × 频率 联合网格回测，按 IS Sharpe 选最优；
- OOS = 2024-07-01 .. 样本末：固定 IS 所选因子与参数评估（不做任何 IS 后调整）；
- 因子归一化只用截至 t 的数据（滚动 252 日分位），禁止全样本分位（修复 v1 rc() 泄漏）；
  纯 rev60/base/f1 用原始值（TopK 与 Spearman 对单调变换不变，无需归一化）；
- 全程无未来函数：信号 r 收盘确定 -> NAV(r+1) 成交 -> 首笔收益 ret[r+2]。
输出: results/research/industry_fund_is_oos.json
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
from scripts.research_industry_fund_specificity import time_series_ic  # noqa: E402
from scripts.research_industry_rotation import rebalance_dates, stats  # noqa: E402
from scripts.research_industry_rotation_etf import load_nav_wide_acc  # noqa: E402
from scripts.research_tfr_a_share_sector_policy import NAV_DIR  # noqa: E402

POOL_PATH = ROOT / "data" / "research" / "industry_fund_pool.json"
OUT_PATH = ROOT / "results" / "research" / "industry_fund_is_oos.json"
DATA_START = pd.Timestamp("2023-04-04")  # rev60 全行业首个有值日（60 日价格预热完成）
IS_START, IS_END = DATA_START, pd.Timestamp("2024-06-30")
OOS_START = pd.Timestamp("2024-07-01")
GRID_K = (3, 5, 7, 10)
GRID_FREQ = ("2W", "M")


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
    """组合因子：各输入先做滚动分位，再等权平均（单侧 NaN 按 0 补，同旧口径）。"""
    out = None
    for fr in frames:
        r = pct_roll(fr)
        out = r if out is None else out.add(r, fill_value=0)
    return out / len(frames)


def rotation(fac, ind_ret, k, freq, investable):
    """信号 r -> NAV(r+1) 成交 -> 首笔 ret[r+2]；行业等权、池内基金等权。"""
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
    for d in dates:
        for r, e in eff_from.items():
            if e == d:
                row = fac.loc[r].dropna()
                row = row[row.index.isin(investable)]
                selected = list(row.nlargest(k).index) if len(row) >= k else list(row.index)
        if selected:
            vals = ind_ret.loc[d, selected].dropna()
            if len(vals):
                port_ret.loc[d] = float(vals.mean())
    return port_ret


def by_year(port, bench):
    df = pd.concat([port.rename("p"), bench.rename("b")], axis=1).dropna()
    return {y: round(float((1 + g["p"]).prod() - 1), 4) for y, g in df.groupby(df.index.year)}


def main():
    pools = json.loads(POOL_PATH.read_text(encoding="utf-8"))
    pool_of = {c: p["funds"] for c, p in pools.items() if p["funds"]}
    investable = sorted(pool_of)
    fund_union = sorted({c for cs in pool_of.values() for c in cs})

    nav = load_nav_wide_acc(NAV_DIR, fund_union)
    ret = nav.pct_change(fill_method=None)
    ret = ret[ret.index >= "2023-01-01"]
    ind_ret = pd.DataFrame({c: ret[list(pool_of[c])].mean(axis=1, skipna=True)
                            for c in investable}).sort_index()
    bench_pool = ind_ret.mean(axis=1, skipna=True)

    # 候选因子（只用截至 t 的数据）
    panels = llm_factors_wide(fill_zero=False)
    for kk in panels:
        panels[kk].index = pd.to_datetime(panels[kk].index)
    prices = load_returns()
    prices.index = pd.to_datetime(prices.index)
    bull = panels["bull_ratio_llm"]
    n_llm = panels["n_llm"]
    f1 = bull * np.log1p(n_llm.fillna(0))
    rev20 = -prices.pct_change(20, fill_method=None)
    rev60 = -prices.pct_change(60, fill_method=None)
    rev120 = -prices.pct_change(120, fill_method=None)
    cands = {
        "base": bull,
        "f1": f1,
        "rev60": rev60,  # 原始反转值（TopK/IC 对单调变换不变）
        "f7_20": rc(rev20, bull),
        "f7_60": rc(rev60, bull),
        "f7_120": rc(rev120, bull),
        "f7_60_f1": rc(rev60, f1),
    }

    def eval_window(port, bench, w0, w1):
        if w0 is None and w1 is None:
            return stats(port, bench)
        if w1 is not None:
            return stats(port.loc[w0:w1], bench.loc[w0:w1])
        return stats(port.loc[w0:], bench.loc[w0:])

    def run_grid(fac, ind, bench, w0, w1):
        """全面板连续调仓日历运行，评估窗口 [w0, w1] 切片。"""
        out = {}
        for fname, fac_panel in fac.items():
            for k in GRID_K:
                for freq in GRID_FREQ:
                    p = rotation(fac_panel, ind, k, freq, investable)
                    st = eval_window(p, bench, w0, w1)
                    if not st:
                        continue
                    key = "%s_k%d_%s" % (fname, k, freq)
                    out[key] = {"factor": fname, "k": k, "freq": freq,
                                "stats": st,
                                "is_sharpe": st["port"]["sharpe"],
                                "is_excess_ann": st["excess_ann"]}
        return out

    print("网格: %d 因子 x %d TopK x %d freq = %d 组合" % (
        len(cands), len(GRID_K), len(GRID_FREQ), len(cands) * len(GRID_K) * len(GRID_FREQ)))
    print("IS: %s .. %s | OOS: %s .. %s" % (
        IS_START.date(), IS_END.date(), OOS_START.date(), ret.index.max().date()))

    # ---- IS 网格（连续日历，评估窗口=IS）----
    is_grid = run_grid(cands, ind_ret, bench_pool, IS_START, IS_END)
    ranking = sorted(is_grid.items(), key=lambda kv: -kv[1]["is_sharpe"])
    print("\n=== IS 网格 Top8（按 IS Sharpe；连续日历切片评估）===")
    for key, r in ranking[:8]:
        st = r["stats"]
        print("%-18s IS_Sharpe=%5.3f 年化=%7.4f 超额=%+.4f 回撤=%7.4f" % (
            key, st["port"]["sharpe"], st["port"]["ann"], st["excess_ann"], st["port"]["max_dd"]))

    top3 = [ranking[0][0], ranking[1][0], ranking[2][0]]
    print("\nIS 选定: %s / %s / %s" % tuple(top3))

    def oos_eval(key, cfg):
        p_full = rotation(cands[cfg["factor"]], ind_ret, cfg["k"], cfg["freq"], investable)
        p = p_full.loc[OOS_START:]
        b = bench_pool.loc[OOS_START:]
        st = stats(p, b)
        yy = by_year(p, b)
        df = pd.concat([p.rename("p"), b.rename("b")], axis=1).dropna()
        h2 = df[df.index < "2025-01-01"]
        yy_h2 = round(float((1 + h2["p"]).prod() - 1), 4) if len(h2) else None
        return {"config": {"factor": cfg["factor"], "k": cfg["k"], "freq": cfg["freq"]},
                "stats": st, "by_year": yy, "2024H2": yy_h2,
                "is_sharpe": cfg["is_sharpe"]}, p

    # ---- OOS 固定参数（同一连续日历切片）----
    oos_out, oos_curves = {}, {}
    print("\n=== OOS（固定 IS 参数，连续日历）===")
    for key in top3:
        rec, p = oos_eval(key, is_grid[key])
        oos_out[key] = rec
        oos_curves[key] = p
        st = rec["stats"]
        print("%-18s OOS_Sharpe=%5.3f 年化=%7.4f 超额=%+.4f 回撤=%7.4f | 2024H2=%+.4f 2025=%+.4f 2026=%+.4f" % (
            key, st["port"]["sharpe"], st["port"]["ann"], st["excess_ann"], st["port"]["max_dd"],
            rec["2024H2"] or float("nan"), rec["by_year"].get(2025, float("nan")),
            rec["by_year"].get(2026, float("nan"))))

    # ---- 全样本选参对照（乐观偏差）----
    full_grid = run_grid(cands, ind_ret, bench_pool, None, None)
    full_rank = sorted(full_grid.items(), key=lambda kv: -kv[1]["is_sharpe"])[0]
    full_key = full_rank[0]
    rec, _ = oos_eval(full_key, full_grid[full_key])
    st_full, yy_full = rec["stats"], rec["by_year"]
    print("\n=== 对照：全样本选参（乐观偏差）===")
    print("%-18s FULL_Sharpe=%5.3f 年化=%7.4f 超额=%+.4f 回撤=%7.4f | 2024H2=%+.4f 2025=%+.4f 2026=%+.4f" % (
        full_key, st_full["port"]["sharpe"], st_full["port"]["ann"], st_full["excess_ann"],
        st_full["port"]["max_dd"], rec["2024H2"] or float("nan"), yy_full.get(2025, float("nan")),
        yy_full.get(2026, float("nan"))))

    # ---- IS vs OOS 特异性对照（自身池时序 IC，H10）----
    fwd_of = {}
    for c, codes in pool_of.items():
        nv = nav[list(codes)].dropna(axis=1, how="all")
        panel = nv.shift(-11) / nv.shift(-1) - 1.0
        counts = panel.count(axis=1)
        f = panel.mean(axis=1, skipna=True)
        f[counts < 1] = np.nan
        fwd_of[c] = f.sort_index()
    spec = {}
    use_codes = [c for c in pool_of if c in bull and bull[c].dropna().shape[0] >= 40]
    for fname in ["base", "f7_60", "f1"]:
        fac = cands[fname]
        is_ics, oos_ics = [], []
        for c in use_codes:
            i1 = time_series_ic(fac[c].loc[IS_START:IS_END], fwd_of[c].loc[IS_START:IS_END])
            i2 = time_series_ic(fac[c].loc[OOS_START:], fwd_of[c].loc[OOS_START:])
            if i1:
                is_ics.append(i1["ic"])
            if i2:
                oos_ics.append(i2["ic"])
        spec[fname] = {
            "is_mean": round(float(np.mean(is_ics)), 4) if is_ics else None,
            "is_pos_pct": round(float((np.array(is_ics) > 0).mean()), 3) if is_ics else None,
            "oos_mean": round(float(np.mean(oos_ics)), 4) if oos_ics else None,
            "oos_pos_pct": round(float((np.array(oos_ics) > 0).mean()), 3) if oos_ics else None,
        }
        print("\n特异性对照 %-6s IS own_IC=%+.4f(%3.0f%%正) -> OOS own_IC=%+.4f(%3.0f%%正)" % (
            fname, spec[fname]["is_mean"], spec[fname]["is_pos_pct"] * 100,
            spec[fname]["oos_mean"], spec[fname]["oos_pos_pct"] * 100))

    payload = {
        "meta": {"data_start": str(DATA_START.date()),
                 "is": [str(IS_START.date()), str(IS_END.date())],
                 "oos_start": str(OOS_START.date()),
                 "oos_end": str(ret.index.max().date()),
                 "calendar": "continuous from DATA_START, window-sliced evaluation",
                 "normalization": "rolling-252 pct for combos; raw values for rev60/base/f1",
                 "grid": {"factors": list(cands), "k": list(GRID_K), "freq": list(GRID_FREQ)},
                 "n_industries_investable": len(investable), "n_funds": len(fund_union)},
        "is_grid_top10": {k: v for k, v in ranking[:10]},
        "is_grid_all": is_grid,
        "selected_is_top3": top3,
        "oos": oos_out,
        "full_sample_selected": {full_key: full_grid[full_key]},
        "full_sample_selected_oos": {"stats": st_full, "by_year": yy_full, "2024H2": rec["2024H2"]},
        "specificity_is_vs_oos": spec,
        "bench": {"pool_bench_by_year": by_year(bench_pool, bench_pool)},
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n已保存 -> %s" % OUT_PATH)


if __name__ == "__main__":
    main()
