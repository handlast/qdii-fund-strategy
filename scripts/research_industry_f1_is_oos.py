"""f1（研报数加权看多）严格 IS/OOS 验证 v1（研究级）。

背景：行业研究链审查修复后，f1_nweight 是唯一稳定正 alpha 因子（指数 22.0%、
ETF 17.7%、基金池 19.7%），但其 IS 期（2023-04~2024-06）无信号、时序 IC 为负，
需要回答：f1 的 alpha 是否可靠、来自"筛选（只选有研报行业）"还是"排序（看多强度）"。

方法论约束（用户要求：测试与样本分开、无未来函数）：
- 数据起点 DATA_START=2023-04-04，全脚本从 DATA_START 连续运行同一调仓日历，评估按窗口切片；
- IS = DATA_START .. 2024-06-30：候选因子 x TopK x 频率 网格，按 IS Sharpe 选最优；
- OOS = 2024-07-01 .. 样本末：固定 IS 参数评估（不做 IS 后调整）；
- 因子：f1 用原始值（单调变换下 TopK/IC 不变），组合因子 f1r60 用滚动 252 日分位（只用截至 t 的数据）；
- 无未来函数：信号 r 收盘确定 -> NAV(r+1) 成交 -> 首笔收益 ret[r+2]；
- max_dd 为 cumprod 真实净值回撤（修复后 stats()）。
输出: results/research/industry_f1_is_oos.json
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts.industry_factor_llm_check import llm_factors_wide  # noqa: E402
from scripts.industry_factor_mine import load_returns  # noqa: E402
from scripts.research_industry_fund_is_oos import (  # noqa: E402
    rotation, by_year, pct_roll, rc,
    DATA_START, IS_START, IS_END, OOS_START, GRID_K, GRID_FREQ)
from scripts.research_industry_rotation import rebalance_dates, stats  # noqa: E402
from scripts.research_industry_rotation_etf import load_nav_wide_acc  # noqa: E402
from scripts.research_tfr_a_share_sector_policy import NAV_DIR  # noqa: E402

POOL_PATH = ROOT / "data" / "research" / "industry_fund_pool.json"
OUT_PATH = ROOT / "results" / "research" / "industry_f1_is_oos.json"


def cs_ic_series(fac: pd.DataFrame, fwd: pd.DataFrame, min_n: int = 8):
    """逐日横截面 Spearman IC（5 日采样），返回 Series。"""
    common = fac.index.intersection(fwd.index)
    fac, fwd = fac.loc[common], fwd.loc[common]
    days, ics = [], []
    for d in common:
        f, r = fac.loc[d], fwd.loc[d]
        m = f.notna() & r.notna()
        if int(m.sum()) >= min_n:
            rho = f[m].corr(r[m], method="spearman")
            if not np.isnan(rho):
                days.append(d)
                ics.append(rho)
    return pd.Series(ics, index=days).iloc[::5]


def summarize_ic(s: pd.Series, start, end):
    seg = s.loc[start:end]
    if len(seg) < 10:
        return None
    return {"ic": round(float(seg.mean()), 4), "n": int(len(seg)),
            "pos_pct": round(float((seg > 0).mean()), 3),
            "by_year": {str(y): round(float(g.mean()), 4)
                        for y, g in seg.groupby(seg.index.year)}}


def holding_ret_after(fac: pd.DataFrame, ind_ret: pd.DataFrame, k: int,
                      investable, start, end, h: int = 10):
    """调仓日 r 按因子选 TopK，统计生效日 [r+2, r+2+h) 行业等权累计收益（与轮动成交一致）。
    同时给出研报行业等权与池基准对照，分解 f1 的筛选器/排序器贡献。"""
    dates = fac.index.intersection(ind_ret.index)
    fac = fac.loc[dates]
    ind_ret = ind_ret.loc[dates]
    rb = [r for r in rebalance_dates(dates, "2W")
          if r >= start and (end is None or r <= end)]
    idx = {d: i for i, d in enumerate(dates)}
    topk_rows, rep_rows, bench_rows = [], [], []
    for r in rb:
        i = idx[r]
        if i + 2 + h > len(dates):
            break
        seg = dates[i + 2:i + 2 + h]
        row = fac.loc[r].dropna()
        row = row[row.index.isin(investable)]
        if len(row) < 3:
            continue
        tops = list(row.nlargest(k).index)
        topk_rows.append(float((1 + ind_ret.loc[seg, tops].mean(axis=1)).prod() - 1))
        rep_rows.append(float((1 + ind_ret.loc[seg, list(row.index)].mean(axis=1)).prod() - 1))
        bench_rows.append(float((1 + ind_ret.loc[seg].mean(axis=1)).prod() - 1))
    if not topk_rows:
        return None
    return {"n": len(topk_rows),
            "topk": round(float(np.mean(topk_rows)), 4),
            "reports_eq": round(float(np.mean(rep_rows)), 4),
            "pool_bench": round(float(np.mean(bench_rows)), 4)}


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

    panels = llm_factors_wide(fill_zero=False)
    for kk in panels:
        panels[kk].index = pd.to_datetime(panels[kk].index)
    prices = load_returns()
    prices.index = pd.to_datetime(prices.index)
    bull = panels["bull_ratio_llm"]
    n_llm = panels["n_llm"]
    f1 = bull * np.log1p(n_llm.fillna(0))
    rev60 = -prices.pct_change(60, fill_method=None)
    cands = {
        "f1": f1,          # 原始值（筛选器 + 看多排序）
        "base": bull,      # 对照：仅看多强度
        "rev60": rev60,    # 对照：纯反转
        "f1r60": rc(f1, rev60),  # 组合：滚动分位
    }

    def eval_window(port, bench, w0, w1):
        if w0 is None and w1 is None:
            return stats(port, bench)
        if w1 is not None:
            return stats(port.loc[w0:w1], bench.loc[w0:w1])
        return stats(port.loc[w0:], bench.loc[w0:])

    def run_grid(fac, ind, bench, w0, w1):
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
                                "stats": st, "is_sharpe": st["port"]["sharpe"],
                                "is_excess_ann": st["excess_ann"]}
        return out

    print("网格: %d 因子 x %d TopK x %d freq = %d 组合" % (
        len(cands), len(GRID_K), len(GRID_FREQ), len(cands) * len(GRID_K) * len(GRID_FREQ)))
    print("IS: %s .. %s | OOS: %s .. %s" % (
        IS_START.date(), IS_END.date(), OOS_START.date(), ret.index.max().date()))

    # ---- IS 网格 ----
    is_grid = run_grid(cands, ind_ret, bench_pool, IS_START, IS_END)
    ranking = sorted(is_grid.items(), key=lambda kv: -kv[1]["is_sharpe"])
    print("\n=== IS 网格 Top8（按 IS Sharpe）===")
    for key, r in ranking[:8]:
        st = r["stats"]
        print("%-18s IS_Sharpe=%5.3f 年化=%7.4f 超额=%+.4f 回撤=%7.4f" % (
            key, st["port"]["sharpe"], st["port"]["ann"], st["excess_ann"], st["port"]["max_dd"]))
    top3 = [ranking[0][0], ranking[1][0], ranking[2][0]]
    print("\nIS 选定: %s / %s / %s" % tuple(top3))

    # ---- OOS 固定参数 ----
    oos_out = {}
    print("\n=== OOS（固定 IS 参数）===")
    for key in top3:
        cfg = is_grid[key]
        p_full = rotation(cands[cfg["factor"]], ind_ret, cfg["k"], cfg["freq"], investable)
        p = p_full.loc[OOS_START:]
        b = bench_pool.loc[OOS_START:]
        st = stats(p, b)
        yy = by_year(p, b)
        df = pd.concat([p.rename("p"), b.rename("b")], axis=1).dropna()
        h2 = df[df.index < "2025-01-01"]
        yy_h2 = round(float((1 + h2["p"]).prod() - 1), 4) if len(h2) else None
        oos_out[key] = {"config": {"factor": cfg["factor"], "k": cfg["k"], "freq": cfg["freq"]},
                        "stats": st, "by_year": yy, "2024H2": yy_h2,
                        "is_sharpe": cfg["is_sharpe"]}
        print("%-18s OOS_Sharpe=%5.3f 年化=%7.4f 超额=%+.4f 回撤=%7.4f | 2024H2=%+.4f 2025=%+.4f 2026=%+.4f" % (
            key, st["port"]["sharpe"], st["port"]["ann"], st["excess_ann"], st["port"]["max_dd"],
            yy_h2 or float("nan"), yy.get(2025, float("nan")), yy.get(2026, float("nan"))))

    # ---- f1 全参数 OOS 敏感性 ----
    print("\n=== f1 参数敏感性（全部 f1 配置的 OOS）===")
    f1_sens = {}
    for k in GRID_K:
        for freq in GRID_FREQ:
            p = rotation(f1, ind_ret, k, freq, investable).loc[OOS_START:]
            b = bench_pool.loc[OOS_START:]
            st = stats(p, b)
            yy = by_year(p, b)
            df_h2 = pd.concat([p.rename("p"), b.rename("b")], axis=1).dropna()
            h2 = df_h2[df_h2.index < "2025-01-01"]
            yy_h2 = round(float((1 + h2["p"]).prod() - 1), 4) if len(h2) else None
            key = "f1_k%d_%s" % (k, freq)
            f1_sens[key] = {"stats": st, "by_year": yy, "2024H2": yy_h2}
            print("%-12s OOS_Sharpe=%5.3f 年化=%7.4f 超额=%+.4f 回撤=%7.4f | 2024H2=%+.4f 2025=%+.4f 2026=%+.4f" % (
                key, st["port"]["sharpe"], st["port"]["ann"], st["excess_ann"], st["port"]["max_dd"],
                yy_h2 or float("nan"), yy.get(2025, float("nan")), yy.get(2026, float("nan"))))

    # ---- f1 x rev60 分仓（OOS）----
    p1 = rotation(f1, ind_ret, 5, "M", investable)
    p60 = rotation(rev60, ind_ret, 7, "M", investable)
    split = (p1.fillna(0) + p60.fillna(0)) / 2
    split[p1.isna() & p60.isna()] = np.nan
    st_sp = stats(split.loc[OOS_START:], bench_pool.loc[OOS_START:])
    yy_sp = by_year(split.loc[OOS_START:], bench_pool.loc[OOS_START:])
    print("\n=== f1(k5_M) x rev60(k7_M) 分仓 OOS ===")
    print("%-12s OOS_Sharpe=%5.3f 年化=%7.4f 超额=%+.4f 回撤=%7.4f | 2025=%+.4f 2026=%+.4f" % (
        "f1xrev60", st_sp["port"]["sharpe"], st_sp["port"]["ann"], st_sp["excess_ann"],
        st_sp["port"]["max_dd"], yy_sp.get(2025, float("nan")), yy_sp.get(2026, float("nan"))))

    # ---- 全样本选参对照（乐观偏差）----
    full_grid = run_grid(cands, ind_ret, bench_pool, None, None)
    full_rank = sorted(full_grid.items(), key=lambda kv: -kv[1]["is_sharpe"])[0]
    full_key = full_rank[0]
    cfg = full_grid[full_key]
    pf = rotation(cands[cfg["factor"]], ind_ret, cfg["k"], cfg["freq"], investable).loc[OOS_START:]
    st_f = stats(pf, bench_pool.loc[OOS_START:])
    yy_f = by_year(pf, bench_pool.loc[OOS_START:])
    print("\n=== 对照：全样本选参（乐观偏差）===")
    print("%-18s FULL_Sharpe=%5.3f 年化=%7.4f 超额=%+.4f 回撤=%7.4f | 2025=%+.4f 2026=%+.4f" % (
        full_key, st_f["port"]["sharpe"], st_f["port"]["ann"], st_f["excess_ann"],
        st_f["port"]["max_dd"], yy_f.get(2025, float("nan")), yy_f.get(2026, float("nan"))))

    # ---- 机制剖析：横截面 IC ----
    fwd = {}
    for c, codes in pool_of.items():
        nv = nav[list(codes)].dropna(axis=1, how="all")
        panel = nv.shift(-11) / nv.shift(-1) - 1.0
        counts = panel.count(axis=1)
        f = panel.mean(axis=1, skipna=True)
        f[counts < 1] = np.nan
        fwd[c] = f.sort_index()
    fwd_of = pd.DataFrame(fwd).sort_index()
    cs_ic = {}
    print("\n=== 机制剖析：横截面 IC（H10，5 日采样）===")
    for fname in ["f1", "base", "rev60"]:
        s = cs_ic_series(cands[fname], fwd_of)
        cs_ic[fname] = {"is": summarize_ic(s, IS_START, IS_END),
                        "oos": summarize_ic(s, OOS_START, None)}
        i1, i2 = cs_ic[fname]["is"], cs_ic[fname]["oos"]
        print("%-6s IS cs_IC=%+.4f(%3.0f%%正) -> OOS cs_IC=%+.4f(%3.0f%%正)" % (
            fname, i1["ic"], i1["pos_pct"] * 100, i2["ic"], i2["pos_pct"] * 100))

    # ---- 机制剖析：筛选器/排序器分解（2W Top5，信号后 10 日持有）----
    print("\n=== 机制剖析：筛选器/排序器分解（2W Top5，持有 H10）===")
    decomp = {}
    for fname, fac in [("f1", f1), ("base", bull), ("rev60", rev60)]:
        decomp[fname] = {"is": holding_ret_after(fac, ind_ret, 5, investable, IS_START, IS_END),
                         "oos": holding_ret_after(fac, ind_ret, 5, investable, OOS_START, None)}
        d1, d2 = decomp[fname]["is"], decomp[fname]["oos"]
        print("%-6s IS  topk=%+.4f 研报池=%+.4f 池基准=%+.4f | OOS topk=%+.4f 研报池=%+.4f 池基准=%+.4f" % (
            fname, d1["topk"], d1["reports_eq"], d1["pool_bench"],
            d2["topk"], d2["reports_eq"], d2["pool_bench"]))

    cov = (n_llm > 0).sum(axis=1)
    payload = {
        "meta": {"data_start": str(DATA_START.date()), "is": [str(IS_START.date()), str(IS_END.date())],
                 "oos_start": str(OOS_START.date()), "oos_end": str(ret.index.max().date()),
                 "calendar": "continuous from DATA_START, window-sliced evaluation",
                 "normalization": "raw values for f1/base/rev60; rolling-252 pct for f1r60",
                 "grid": {"factors": list(cands), "k": list(GRID_K), "freq": list(GRID_FREQ)},
                 "n_industries_investable": len(investable), "n_funds": len(fund_union),
                 "coverage": {"n_report_daily_mean": round(float(cov.mean()), 1),
                              "n_report_daily_min": int(cov.min()), "n_report_daily_max": int(cov.max())}},
        "is_grid_top8": {k: v for k, v in ranking[:8]},
        "selected_is_top3": top3,
        "oos": oos_out,
        "f1_sensitivity_oos": f1_sens,
        "f1x_rev60_split_oos": {"stats": st_sp, "by_year": yy_sp},
        "full_sample_selected": {full_key: full_grid[full_key]},
        "full_sample_selected_oos": {"stats": st_f, "by_year": yy_f},
        "cs_ic": cs_ic,
        "screening_decomp": decomp,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n已保存 -> %s" % OUT_PATH)


if __name__ == "__main__":
    main()
