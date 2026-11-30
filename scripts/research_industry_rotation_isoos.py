"""行业轮动严格 IS/OOS 验证 v1：rev60_llm_bull/net 补入基金池轮动网格。

背景
----
industry_factor_isoos 已在 IC 层面确认 rev60_llm_bull/net OOS 保持（约 2/3），
但既有轮动网格（research_industry_fund_is_oos / f1_is_oos）只测过 f1/base/rev60/f7，
从未包含这两个因子。本脚本把 6 个注册行业因子 + rev60 基线全部补入同一协议，
回答：IC 层面的 OOS 保持能否兑现为策略层面的 OOS 超额。

协议（与 research_industry_f1_is_oos.py 完全同口径）
- DATA_START=2023-04-04 起连续运行同一调仓日历，评估按窗口切片；
- IS = 2023-04-04 .. 2024-06-30：7 因子 x TopK{3,5,7,10} x freq{2W,M} 网格，
  按 IS Sharpe 选 top3；
- OOS = 2024-07-01 .. 样本末：固定 IS 参数评估（不做 IS 后调整）；
- 全样本选参对照（乐观偏差）；
- 成交：信号 r 收盘确定 -> NAV(r+1) 成交 -> 首笔收益 ret[r+2]（T+1）；
- 因子：rev60_llm_bull/net 为当日截面 rank 等权（无泄漏）；f7_comborev 用滚动
  252 分位（pct_roll 只用 <=t 数据）；f1/base/net_signal/rev60 用原始值
  （TopK/IC 对单调变换不变）；max_dd 为 cumprod 真实净值回撤。

无未来函数
- 信号只用 <=r 数据；组合因子滚动分位只用截至 r 的窗口；全样本分位被禁止；
- 收益从 NAV(r+1) 起计（T+1 成交缓冲），首笔 ret[r+2]；
- IS/OOS 评估窗口严格按日历切片，调仓日历连续不重排。

输出: results/research/industry_rotation_isoos_<date>.json
"""
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts.industry_factor_check import rank_combo  # noqa: E402
from scripts.industry_factor_llm_check import llm_factors_wide  # noqa: E402
from scripts.industry_factor_mine import load_returns  # noqa: E402
from scripts.research_industry_fund_is_oos import (  # noqa: E402
    rotation, by_year, pct_roll, rc,
    DATA_START, IS_START, IS_END, OOS_START, GRID_K, GRID_FREQ)
from scripts.research_industry_rotation import rebalance_dates, stats  # noqa: E402
from scripts.research_industry_rotation_etf import load_nav_wide_acc  # noqa: E402
from scripts.research_tfr_a_share_sector_policy import NAV_DIR  # noqa: E402

POOL_PATH = ROOT / "data" / "research" / "industry_fund_pool.json"
OUT_PATH = ROOT / "results" / "research" / f"industry_rotation_isoos_{date.today().isoformat()}.json"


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


def main() -> None:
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

    # ---- 因子面板（与注册口径一致，全部只用 <=t 数据）----
    panels = llm_factors_wide(fill_zero=False)
    panels0 = llm_factors_wide(fill_zero=True)
    for kk in panels:
        panels[kk].index = pd.to_datetime(panels[kk].index)
        panels0[kk].index = pd.to_datetime(panels0[kk].index)
    prices = load_returns()
    prices.index = pd.to_datetime(prices.index)
    bull = panels["bull_ratio_llm"]
    n_llm = panels["n_llm"]
    net_sig = panels["net_signal"]
    rev60 = -prices.pct_change(60, fill_method=None)
    f1 = bull * np.log1p(n_llm.fillna(0))
    # rev60_llm_bull / rev60_llm_net：当日截面 rank 等权（industry_factor_llm_check 口径）
    base_rank = {"rev60": rev60,
                 "bull_count_z": panels0["bull_count"],
                 "net_signal_z": panels0["net_signal"]}
    rev60_llm_bull = rank_combo(base_rank, ["rev60", "bull_count_z"])
    rev60_llm_net = rank_combo(base_rank, ["rev60", "net_signal_z"])
    # f7_comborev：滚动 252 分位等权（mine2 口径，全样本分位被禁止）
    f7_comborev = rc(rev60, bull)

    cands = {
        "rev60_llm_bull": rev60_llm_bull,
        "rev60_llm_net": rev60_llm_net,
        "f7_comborev": f7_comborev,
        "f1_nweight": f1,
        "bull_ratio_llm": bull,
        "net_signal": net_sig,
        "rev60": rev60,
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

    n_combo = len(cands) * len(GRID_K) * len(GRID_FREQ)
    print("网格: %d 因子 x %d TopK x %d freq = %d 组合" % (
        len(cands), len(GRID_K), len(GRID_FREQ), n_combo))
    print("IS: %s .. %s | OOS: %s .. %s" % (
        IS_START.date(), IS_END.date(), OOS_START.date(), ret.index.max().date()))

    # ---- IS 网格 ----
    is_grid = run_grid(cands, ind_ret, bench_pool, IS_START, IS_END)
    ranking = sorted(is_grid.items(), key=lambda kv: -kv[1]["is_sharpe"])
    print("\n=== IS 网格 Top8（按 IS Sharpe）===")
    for key, r in ranking[:8]:
        st = r["stats"]
        print("%-20s IS_Sharpe=%5.3f 年化=%7.4f 超额=%+.4f 回撤=%7.4f" % (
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
        print("%-20s OOS_Sharpe=%5.3f 年化=%7.4f 超额=%+.4f 回撤=%7.4f | 2024H2=%+.4f 2025=%+.4f 2026=%+.4f" % (
            key, st["port"]["sharpe"], st["port"]["ann"], st["excess_ann"], st["port"]["max_dd"],
            yy_h2 or float("nan"), yy.get(2025, float("nan")), yy.get(2026, float("nan"))))

    # ---- rev60_llm 全参数 OOS 敏感性 ----
    sens = {}
    print("\n=== rev60_llm_net / rev60_llm_bull 全参数 OOS 敏感性 ===")
    for fname in ("rev60_llm_net", "rev60_llm_bull"):
        for k in GRID_K:
            for freq in GRID_FREQ:
                p = rotation(cands[fname], ind_ret, k, freq, investable).loc[OOS_START:]
                b = bench_pool.loc[OOS_START:]
                st = stats(p, b)
                yy = by_year(p, b)
                key = "%s_k%d_%s" % (fname, k, freq)
                sens[key] = {"stats": st, "by_year": yy}
                print("%-24s OOS_Sharpe=%5.3f 年化=%7.4f 超额=%+.4f 回撤=%7.4f | 2025=%+.4f 2026=%+.4f" % (
                    key, st["port"]["sharpe"], st["port"]["ann"], st["excess_ann"],
                    st["port"]["max_dd"], yy.get(2025, float("nan")), yy.get(2026, float("nan"))))

    # ---- 全样本选参对照（乐观偏差）----
    full_grid = run_grid(cands, ind_ret, bench_pool, None, None)
    full_rank = sorted(full_grid.items(), key=lambda kv: -kv[1]["is_sharpe"])[0]
    full_key = full_rank[0]
    cfg = full_grid[full_key]
    pf = rotation(cands[cfg["factor"]], ind_ret, cfg["k"], cfg["freq"], investable).loc[OOS_START:]
    st_f = stats(pf, bench_pool.loc[OOS_START:])
    yy_f = by_year(pf, bench_pool.loc[OOS_START:])
    print("\n=== 对照：全样本选参（乐观偏差）===")
    print("%-20s FULL_Sharpe=%5.3f 年化=%7.4f 超额=%+.4f 回撤=%7.4f | 2025=%+.4f 2026=%+.4f" % (
        full_key, st_f["port"]["sharpe"], st_f["port"]["ann"], st_f["excess_ann"],
        st_f["port"]["max_dd"], yy_f.get(2025, float("nan")), yy_f.get(2026, float("nan"))))

    # ---- 机制剖析：基金池口径横截面 IC（H10，T+1 成交一致）----
    fwd_of = {}
    for c, codes in pool_of.items():
        nv = nav[list(codes)].dropna(axis=1, how="all")
        panel = nv.shift(-11) / nv.shift(-1) - 1.0
        counts = panel.count(axis=1)
        f = panel.mean(axis=1, skipna=True)
        f[counts < 1] = np.nan
        fwd_of[c] = f.sort_index()
    fwd_of = pd.DataFrame(fwd_of).sort_index()
    cs_ic = {}
    print("\n=== 机制剖析：基金池口径横截面 IC（H10，5 日采样）===")
    for fname in ["rev60_llm_net", "rev60_llm_bull", "f7_comborev", "f1_nweight",
                  "bull_ratio_llm", "net_signal", "rev60"]:
        s = cs_ic_series(cands[fname], fwd_of)
        cs_ic[fname] = {"is": summarize_ic(s, IS_START, IS_END),
                        "oos": summarize_ic(s, OOS_START, None)}
        i1, i2 = cs_ic[fname]["is"], cs_ic[fname]["oos"]
        if i1 and i2:
            print("%-16s IS cs_IC=%+.4f(%3.0f%%正) -> OOS cs_IC=%+.4f(%3.0f%%正)" % (
                fname, i1["ic"], i1["pos_pct"] * 100, i2["ic"], i2["pos_pct"] * 100))

    payload = {
        "meta": {"data_start": str(DATA_START.date()),
                 "is": [str(IS_START.date()), str(IS_END.date())],
                 "oos_start": str(OOS_START.date()),
                 "oos_end": str(ret.index.max().date()),
                 "calendar": "continuous from DATA_START, window-sliced evaluation",
                 "normalization": ("rev60_llm_bull/net: cross-sectional rank equal-weight "
                                   "(same-day only); f7_comborev: rolling-252 pct (<=t); "
                                   "f1/base/net_signal/rev60: raw values"),
                 "execution": "signal r close -> NAV(r+1) fill -> first return ret[r+2] (T+1)",
                 "grid": {"factors": list(cands), "k": list(GRID_K), "freq": list(GRID_FREQ)},
                 "n_industries_investable": len(investable),
                 "n_funds": len(fund_union)},
        "is_grid_top8": {k: v for k, v in ranking[:8]},
        "selected_is_top3": top3,
        "oos": oos_out,
        "rev60_llm_sensitivity_oos": sens,
        "full_sample_selected": {full_key: full_grid[full_key]},
        "full_sample_selected_oos": {"stats": st_f, "by_year": yy_f},
        "cs_ic": cs_ic,
        "no_lookahead": [
            "信号只用 <=r 数据；组合因子滚动分位只用截至 r 的窗口",
            "全样本分位被禁止",
            "NAV(r+1) 成交、首笔收益 ret[r+2]（T+1 缓冲）",
            "IS/OOS 评估窗口按日历切片，调仓日历连续不重排",
        ],
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n已保存 -> %s" % OUT_PATH)


if __name__ == "__main__":
    main()
