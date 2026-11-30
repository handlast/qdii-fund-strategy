"""f1 纸面跟踪（paper tracking）初始化 v1（研究级）。

目的：把 f1 候选实盘配置（月频 + 滚动 IS 选参）固化为可重复生成的信号台账，
含每期信号、当前持仓、下一期预告与换仓明细，供后续逐期跟踪验证。

无未来函数约束（用户强调）：
- 每期信号只用截至信号日 r 的数据：
  * 因子值 fac.loc[r]（r 收盘后已知的研报语义/价格数据）；
  * 滚动 IS 选参窗口 [w0, r]（滚动 252 或扩展窗口）：窗口内组合收益只依赖窗口内的
    信号（信号 r' 的持仓收益从 r'+2 起算，r'+2 <= r 时才进入窗口）——纯历史回放；
  * 成交：r 收盘出信号 -> NAV(r+1) 成交 -> 首笔收益 ret[r+2]（与全链回测同口径）。
- 台账中 eff_from > 样本末日的信号标记 pending（信号已生成但持仓尚未开始），
  不参与任何收益统计。
输出: results/research/paper_track_f1.json（每次运行覆盖；含 generated_at）
"""
import json
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts.industry_factor_llm_check import llm_factors_wide  # noqa: E402
from scripts.industry_factor_mine import load_returns  # noqa: E402
from scripts.research_industry_fund_is_oos import (  # noqa: E402
    rotation, rc, DATA_START)
from scripts.research_industry_rotation import rebalance_dates, stats  # noqa: E402
from scripts.research_industry_rotation_etf import load_nav_wide_acc  # noqa: E402
from scripts.research_tfr_a_share_sector_policy import NAV_DIR  # noqa: E402

POOL_PATH = ROOT / "data" / "research" / "industry_fund_pool.json"
OUT_PATH = ROOT / "results" / "research" / "paper_track_f1.json"
WF_K = (3, 5, 7)


def wf_signals(cands, ind_ret, bench, freq, investable, lookback=252, expand=False):
    """滚动 IS walk-forward 信号台账（无未来函数，见模块 docstring）。"""
    facs = {}
    common = ind_ret.index
    for fname, fac in cands.items():
        d = fac.index.intersection(ind_ret.index)
        facs[fname] = fac.loc[d]
        common = common.intersection(d)
    dates = common
    rb = [r for r in rebalance_dates(dates, freq) if r >= DATA_START]
    idx = {d: i for i, d in enumerate(dates)}
    pre = {}
    for fname, fac in facs.items():
        for k in WF_K:
            pre[(fname, k)] = rotation(fac, ind_ret, k, freq, investable)

    signals = []
    last_date = dates[-1]
    for r in rb:
        i = idx[r]
        eff = dates[i + 2] if i + 2 < len(dates) else None
        if eff is None and r != rb[-1]:
            break  # 仅允许最后一个调仓日无生效日（pending 预告）
        # ---- 选参：只用截至 r 的窗口 ----
        if expand:
            w0 = DATA_START
        else:
            look_dates = dates[dates <= r]
            w0 = look_dates[max(0, len(look_dates) - lookback)]
        best_key, best_sharpe = None, -1e9
        for (fname, k), p in pre.items():
            st = stats(p.loc[w0:r], bench.loc[w0:r])
            if st and st["port"]["sharpe"] > best_sharpe:
                best_sharpe = st["port"]["sharpe"]
                best_key = (fname, k)
        if best_key is None:
            continue
        fname, k = best_key
        # ---- 信号：r 日因子选 TopK（只用 r 及之前数据）----
        row = facs[fname].loc[r].dropna()
        row = row[row.index.isin(investable)]
        sel = list(row.nlargest(k).index) if len(row) >= k else list(row.index)
        signals.append({
            "signal_date": str(r.date()),
            "eff_from": str(eff.date()) if eff is not None else None,
            "pending": eff is None or eff > last_date,
            "factor": fname,
            "k": k,
            "is_sharpe": round(float(best_sharpe), 4),
            "selected": sel,
        })
    return signals


def main():
    pools = json.loads(POOL_PATH.read_text(encoding="utf-8"))
    pool_of = {c: p["funds"] for c, p in pools.items() if p["funds"]}
    name_of = {c: p["name"] for c, p in pools.items() if p["funds"]}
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
    f1 = bull * np.log1p(panels["n_llm"].fillna(0))
    rev60 = -prices.pct_change(60, fill_method=None)
    cands = {"f1": f1, "base": bull, "rev60": rev60, "f1r60": rc(f1, rev60)}

    print("样本末: %s | 池: %d 行业 / %d 基金" % (ret.index.max().date(), len(investable), len(fund_union)))
    track = {"meta": {"generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                      "data_end": str(ret.index.max().date()),
                      "rules": ["signal r close -> NAV(r+1) -> first ret[r+2]",
                                "rolling IS selection window [w0, r] only",
                                "pending = eff_from beyond sample end"]},
             "modes": {}}

    for mode, lookback, expand in (("M_rolling252", 252, False), ("M_expand", 0, True)):
        signals = wf_signals(cands, ind_ret, bench_pool, "M", investable,
                             lookback=lookback, expand=expand)
        # 已生效信号（无未来）：eff_from <= 样本末
        active = [s for s in signals if not s["pending"]]
        current = active[-1] if active else None
        prev = active[-2] if len(active) >= 2 else None
        pending = [s for s in signals if s["pending"]]

        # 换仓明细（当前 vs 上一期）
        diff = None
        if current and prev:
            cset, pset = set(current["selected"]), set(prev["selected"])
            diff = {"added": sorted(cset - pset), "removed": sorted(pset - cset),
                    "kept": sorted(cset & pset)}
        # 当前持仓基金清单
        pos = None
        if current:
            pos = {c: {"name": name_of.get(c, c), "funds": pool_of[c]}
                   for c in current["selected"]}
        mode_rec = {"n_signals": len(signals), "n_active": len(active),
                    "signals": signals, "current": current, "previous": prev,
                    "diff_vs_previous": diff, "positions": pos,
                    "pending": pending[-1] if pending else None}
        track["modes"][mode] = mode_rec

        print("\n========== %s ==========" % mode)
        print("信号总数: %d（已生效 %d）" % (len(signals), len(active)))
        if current:
            print("当前持仓（信号 %s，%s 生效，因子=%s k=%d is_Sharpe=%.3f）:" % (
                current["signal_date"], current["eff_from"], current["factor"],
                current["k"], current["is_sharpe"]))
            for c in current["selected"]:
                print("   %s %s（%d 只基金）" % (c, name_of.get(c, ""), len(pool_of[c])))
            if diff:
                print("换仓 vs 上一期: +%s  -%s" % (
                    [name_of.get(x, x) for x in diff["added"]],
                    [name_of.get(x, x) for x in diff["removed"]]))
        if pending:
            p0 = pending[-1]
            print("下一期预告（信号 %s，因子=%s k=%d，%s 生效，pending 未计入收益）:" % (
                p0["signal_date"], p0["factor"], p0["k"], p0["eff_from"]))
            print("   " + ", ".join("%s %s" % (c, name_of.get(c, "")) for c in p0["selected"]))

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(track, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n已保存 -> %s" % OUT_PATH)


if __name__ == "__main__":
    main()
