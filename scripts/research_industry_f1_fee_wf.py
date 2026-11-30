"""f1 费用敏感性 + 滚动 IS walk-forward 验证 v1（研究级）。

背景：f1 是唯一稳定正 alpha 候选（OOS 8/8 配置正 Sharpe），但需回答两个"可用性"问题：
  A. 费用（申赎费）后还剩多少 alpha？——按实际换仓率计费，两档费率；
  B. 滚动 IS 选参能否在事前选中好配置？——每期调仓日用截至 r 的滚动窗口回测选 (因子, TopK)，
     下期按所选配置调仓（无未来函数），对比固定 f1 / 固定 rev60 / 池基准。

方法论约束（用户要求：测试与样本分开、无未来函数）：
- 数据起点 DATA_START=2023-04-04，连续调仓日历，窗口切片评估；
- 滚动 IS 窗口 = 截至信号日 r 的过去 252 个交易日（扩展窗口对照）；
- 因子：f1/base/rev60 原始值，f1r60 用滚动 252 日分位（预计算，只用截至 t 的数据）；
- 无未来函数：信号 r 收盘确定 -> NAV(r+1) 成交 -> 首笔收益 ret[r+2]；
- max_dd 为 cumprod 真实净值回撤；基准=72 行业池等权。
输出: results/research/industry_f1_fee_wf.json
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
    DATA_START, IS_START, IS_END, OOS_START, GRID_K)
from scripts.research_industry_rotation import rebalance_dates, stats  # noqa: E402
from scripts.research_industry_rotation_etf import load_nav_wide_acc  # noqa: E402
from scripts.research_tfr_a_share_sector_policy import NAV_DIR  # noqa: E402

POOL_PATH = ROOT / "data" / "research" / "industry_fund_pool.json"
OUT_PATH = ROOT / "results" / "research" / "industry_f1_fee_wf.json"
WF_K = (3, 5, 7)
# 费率档（每笔换仓成本 = 申购费 + 赎回费；2W 持有约 14 天赎回 0.5%，M 约 30 天赎回 0.25%）
FEE_TIERS = {
    "discount": {"2W": 0.0030, "M": 0.0020},
    "base":     {"2W": 0.0065, "M": 0.0040},
    "pessimistic": {"2W": 0.0100, "M": 0.0060},
}


def rotation_with_hist(fac, ind_ret, k, freq, investable):
    """同 is_oos.rotation，额外返回每次调仓的选择历史（用于计算实际换仓率）。"""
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
    hist = {}
    for d in dates:
        for r, e in eff_from.items():
            if e == d:
                row = fac.loc[r].dropna()
                row = row[row.index.isin(investable)]
                selected = list(row.nlargest(k).index) if len(row) >= k else list(row.index)
                hist[d] = {"signal": r, "selected": selected}
        if selected:
            vals = ind_ret.loc[d, selected].dropna()
            if len(vals):
                port_ret.loc[d] = float(vals.mean())
    return port_ret, hist


def apply_fee(port_ret, hist, freq, fee_rate):
    """按实际换仓比例在生效日扣费：cost = turnover * fee_rate（等权组合）。"""
    out = port_ret.copy()
    prev = set()
    for d, h in hist.items():
        cur = set(h["selected"])
        if not cur:
            continue
        turnover = 1.0 - (len(prev & cur) / len(cur)) if prev else 1.0
        out.loc[d] = out.loc[d] - turnover * fee_rate[freq]
        prev = cur
    return out


def wf_rotation(cands, ind_ret, bench, freq, investable, lookback=252, expand=False):
    """滚动 IS walk-forward：每期调仓日 r，用截至 r 的窗口（滚动 252 或扩展）回测选
    (因子, TopK)，r 收盘出信号 -> r+2 生效。返回组合收益与选择历史。"""
    facs = {}
    common = ind_ret.index
    for fname, fac in cands.items():
        d = fac.index.intersection(ind_ret.index)
        facs[fname] = fac.loc[d]
        common = common.intersection(d)
    dates = common
    rb = [r for r in rebalance_dates(dates, freq) if r >= DATA_START]
    idx = {d: i for i, d in enumerate(dates)}
    # 预计算每个 (因子, k) 的全期组合序列（pct_roll 只依赖截至 t 数据，窗口切片安全）
    pre = {}
    for fname, fac in facs.items():
        for k in WF_K:
            p, _ = rotation_with_hist(fac, ind_ret, k, freq, investable)
            pre[(fname, k)] = p

    choices = {}
    port_ret = pd.Series(np.nan, index=dates)
    for r in rb:
        i = idx[r]
        if i + 2 >= len(dates):
            break
        eff = dates[i + 2]
        # ---- 选参：截至 r 的窗口 ----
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
        choices[eff] = {"signal": r, "factor": fname, "k": k, "is_sharpe": round(float(best_sharpe), 4)}
        # ---- 该期持仓：按所选配置在 r 的信号选 TopK ----
        row = facs[fname].loc[r].dropna()
        row = row[row.index.isin(investable)]
        sel = list(row.nlargest(k).index) if len(row) >= k else list(row.index)
        # 逐日填充直到下一生效日（信号只用 r 日及之前数据，无未来函数）
        next_rb = [x for x in rb if x > r]
        nxt = next_rb[0] if next_rb else None
        nxt_eff = idx[nxt] + 2 if nxt is not None and idx[nxt] + 2 < len(dates) else len(dates)
        for d in dates[i + 2:nxt_eff]:
            vals = ind_ret.loc[d, sel].dropna()
            if len(vals):
                port_ret.loc[d] = float(vals.mean())
    return port_ret, choices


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
    f1 = bull * np.log1p(panels["n_llm"].fillna(0))
    rev60 = -prices.pct_change(60, fill_method=None)
    cands = {"f1": f1, "base": bull, "rev60": rev60, "f1r60": rc(f1, rev60)}

    out = {"meta": {"data_start": str(DATA_START.date()),
                    "oos_start": str(OOS_START.date()), "oos_end": str(ret.index.max().date()),
                    "fee_tiers": FEE_TIERS, "wf_k": list(WF_K),
                    "calendar": "continuous from DATA_START, window-sliced evaluation"}}

    # ================= Part A: 费用敏感性 =================
    print("=== A. 费用敏感性（按实际换仓率计费；OOS 2024-07-01 起）===")
    fee_out = {}
    cfgs = [("f1", 3, "M"), ("f1", 5, "M"), ("f1", 5, "2W"), ("f1", 7, "M"),
            ("rev60", 7, "M"), ("rev60", 10, "M")]
    for fname, k, freq in cfgs:
        p_full, hist = rotation_with_hist(cands[fname], ind_ret, k, freq, investable)
        # 实际换仓率（OOS 期间均值）
        os_hist = {d: h for d, h in hist.items() if d >= OOS_START}
        prev, tos = None, []
        for d, h in os_hist.items():
            cur = set(h["selected"])
            if cur:
                tos.append(1.0 - (len(prev & cur) / len(cur)) if prev is not None else 1.0)
            prev = cur
        turnover = float(np.mean(tos)) if tos else float("nan")
        key = "%s_k%d_%s" % (fname, k, freq)
        p = p_full.loc[OOS_START:]
        b = bench_pool.loc[OOS_START:]
        rec = {"turnover_per_rebalance": round(turnover, 3), "n_rebalance": len(os_hist),
               "no_fee": {"stats": stats(p, b), "by_year": by_year(p, b)}}
        for tier, fee_rate in FEE_TIERS.items():
            pf = apply_fee(p_full, hist, freq, fee_rate).loc[OOS_START:]
            rec[tier] = {"stats": stats(pf, b), "by_year": by_year(pf, b)}
        fee_out[key] = rec
        nf, db = rec["no_fee"]["stats"], rec["discount"]["stats"]
        pb = rec["pessimistic"]["stats"]
        print("%-14s 换仓=%.0f%% 调仓=%d | 无费 年化=%7.4f 超额=%+.4f DD=%6.4f | 折扣 年化=%7.4f 超额=%+.4f | 悲观 年化=%7.4f 超额=%+.4f" % (
            key, turnover * 100, len(os_hist),
            nf["port"]["ann"], nf["excess_ann"], nf["port"]["max_dd"],
            db["port"]["ann"], db["excess_ann"], pb["port"]["ann"], pb["excess_ann"]))
    out["fee_sensitivity"] = fee_out

    # ================= Part B: 滚动 IS walk-forward =================
    print("\n=== B. 滚动 IS walk-forward（每期选因子 x TopK；对比固定配置）===")
    wf_out = {}
    for freq in ("2W", "M"):
        for mode, lookback, expand in (("rolling252", 252, False), ("expand", 0, True)):
            p_wf, choices = wf_rotation(cands, ind_ret, bench_pool, freq, investable,
                                        lookback=lookback, expand=expand)
            p = p_wf.loc[OOS_START:]
            b = bench_pool.loc[OOS_START:]
            st = stats(p, b)
            yy = by_year(p, b)
            from collections import Counter, defaultdict
            dist = Counter((c["factor"], c["k"]) for c in choices.values() if c.get("signal") >= OOS_START)
            dist_s = {("%s_k%d" % kk): v for kk, v in sorted(dist.items())}
            by_year_c = defaultdict(Counter)
            for c in choices.values():
                if c.get("signal") >= OOS_START:
                    by_year_c[c["signal"].year][c["factor"]] += 1
            by_year_c_s = {str(y): dict(v) for y, v in sorted(by_year_c.items())}
            wf_out["%s_%s" % (freq, mode)] = {"stats": st, "by_year": yy, "choices": dist_s,
                                              "choices_by_year": by_year_c_s}
            print("%-12s OOS_Sharpe=%5.3f 年化=%7.4f 超额=%+.4f DD=%6.4f | 2025=%+.4f 2026=%+.4f | 选择=%s" % (
                "%s_%s" % (freq, mode), st["port"]["sharpe"], st["port"]["ann"],
                st["excess_ann"], st["port"]["max_dd"], yy.get(2025, float("nan")),
                yy.get(2026, float("nan")), dist_s))
            print("         分年选择: %s" % by_year_c_s)
    out["walkforward"] = wf_out

    # 固定配置对照（OOS）
    fixed = {}
    for fname, k, freq in cfgs:
        p, _ = rotation_with_hist(cands[fname], ind_ret, k, freq, investable)
        p = p.loc[OOS_START:]
        st = stats(p, bench_pool.loc[OOS_START:])
        yy = by_year(p, bench_pool.loc[OOS_START:])
        key = "%s_k%d_%s" % (fname, k, freq)
        fixed[key] = {"stats": st, "by_year": yy}
    out["fixed_oos_ref"] = fixed
    print("\n（对照）固定配置 OOS：")
    for key, r in fixed.items():
        st = r["stats"]
        print("%-14s 年化=%7.4f 超额=%+.4f Sharpe=%5.3f DD=%6.4f" % (
            key, st["port"]["ann"], st["excess_ann"], st["port"]["sharpe"], st["port"]["max_dd"]))

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n已保存 -> %s" % OUT_PATH)


if __name__ == "__main__":
    main()
