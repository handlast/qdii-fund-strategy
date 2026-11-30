"""行业因子严格 IS/OOS 分离验证：6 个已注册行业因子 + LLM 原始因子 + 基线。

背景
----
已注册行业因子（data/factor/registered_industry_factors.json，H20）的 IC 为全样本口径，
本身包含 OOS 信息，不能作为"可预测性成立"的证据。本脚本做严格样本外验证：

  IS  = 2023-04-04 ~ 2024-06-30（pct_roll 60 日 warmup 完成后的首个交易日）
  OOS = 2024-07-01 ~ 数据末

协议（测试与样本分离）
  1. IS 上对全部 (因子, H∈{5,10,20}) 计算逐日截面 Spearman IC；IS 收益窗口必须
     完整落在 IS 内（t+h <= IS 末），不跨样本。
  2. 选择规则：IS 5 日采样 ICIR 最高，且 IC>0、采样日 n>=20；选定后 (因子, H) 固定到 OOS。
  3. OOS 用固定参数评估：IC/ICIR/正IC率/分年/分半年，并与 IS 对照。
  4. 6 个注册因子按注册配置 H20 另出 IS/OOS 对照表（参考口径：注册值本身是全样本
     选的、含 OOS 信息，其 OOS 数字只作参考，不作干净声明）。

双口径说明（2026-08-16 实测发现）
  - 5 日采样（repo 惯例）对研报稀疏因子（f1_nweight/bull_ratio_llm）相位脆弱：
    f1 H20 全样本 5 相位采样均值 spread 0.082（注册值 0.0659 恰在相位最高点），
    日频均值仅 0.020；而 rev60_llm_bull/net 等平滑因子相位稳健（spread < 0.01）。
  - 故每个统计量同时给 s5（5 日采样，repo 惯例）与 daily（日频全用）两列；
    选择规则仍按预先声明的 s5 ICIR，daily 列用于稳健性对照。

无未来函数
  - 因子在 t 只用 <=t 数据：f1/f7 的滚动 252 分位（pct_roll）只用截至 t 的窗口；
    全样本分位被禁止；截面 rank 组合只用当日截面。
  - 收益 fwd = close(t+h)/close(t) - 1：信号在 t 收盘生成、t 收盘成交、持有 h 日。
    行业研究无基金赎回约束，故无 t+1 成交缓冲（与既有行业 IC 口径一致）。
  - OOS 收益窗口只用 OOS 内价格计算；IS 收益只用 IS 内价格计算（t+h <= IS 末）。

用法: python scripts/research_industry_factor_isoos.py [--out results/research/xxx.json]
输出: results/research/industry_factor_isoos_<date>.json
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.industry_factor_check import daily_ic, market_factors, rank_combo, summarize  # noqa: E402
from scripts.industry_factor_llm_check import llm_factors_wide  # noqa: E402
from scripts.industry_factor_mine import load_returns  # noqa: E402
from scripts.research_industry_factor_mine2 import rank_combo as rank_combo_roll  # noqa: E402

OUT_PATH = ROOT / "results" / "research" / f"industry_factor_isoos_{date.today().isoformat()}.json"
HORIZONS = (5, 10, 20)
IS_START = "2023-04-04"
IS_END = "2024-06-30"
OOS_START = "2024-07-01"
MIN_SAMPLED = 20

# 6 个已注册行业因子（data/factor/registered_industry_factors.json，均按 H20 注册）
REGISTERED = ("bull_ratio_llm", "net_signal", "rev60_llm_bull", "rev60_llm_net",
              "f1_nweight", "f7_comborev")

# 候选：注册 6 + LLM 原始 5（_z 后缀 = 零填充口径，与 industry_factor_llm_check 一致）
#       + 基线 2（纯反转 / 纯动量，验证语义因子相对市场因子的增量）
CANDIDATES = (*REGISTERED,
              "n_llm_z", "bull_count_z", "bear_count_z", "low_conf_count_z", "net_signal_z",
              "rev60", "mom_20")


def build_panels(prices: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """与注册口径一致的因子宽表（date x ths_code）。"""
    mf = market_factors(prices)
    l3 = llm_factors_wide(fill_zero=False)
    lz0 = llm_factors_wide(fill_zero=True)
    panels = dict(mf)
    panels.update(l3)
    panels.update({f"{k}_z": v for k, v in lz0.items()})
    panels["rev60"] = -mf["mom_60"]
    # rev60_llm_bull / rev60_llm_net：截面 rank 等权（industry_factor_llm_check 口径）
    panels["rev60_llm_bull"] = rank_combo(panels, ["rev60", "bull_count_z"])
    panels["rev60_llm_net"] = rank_combo(panels, ["rev60", "net_signal_z"])
    # f1_nweight：bull_ratio * log1p(n)，无研报日 n=0（research_industry_factor_mine2 口径）
    panels["f1_nweight"] = l3["bull_ratio_llm"] * np.log1p(l3["n_llm"].fillna(0))
    # f7_comborev：滚动 252 分位（pct_roll 只用 <=t）等权（mine2 口径，全样本分位被禁止）
    panels["f7_comborev"] = rank_combo_roll(panels, ["rev60", "bull_ratio_llm"])
    return panels


def daily_summary(ic: pd.Series) -> dict | None:
    if len(ic) == 0:
        return None
    mean = float(ic.mean())
    sd = float(ic.std(ddof=1))
    return {"ic": round(mean, 4),
            "icir": round(mean / sd, 3) if sd and sd > 0 else 0.0,
            "pos_pct": round(float((ic > 0).mean()), 3),
            "n": int(len(ic))}


def ic_stats(factor_wide: pd.DataFrame, prices_period: pd.DataFrame, h: int):
    """区间 IC：fwd 只用区间内价格（t+h 落在区间外则 NaN），逐日截面 Spearman。
    返回 (ic 序列, 5 日采样摘要, 日频摘要)。"""
    fwd = prices_period.shift(-h) / prices_period - 1
    ic = daily_ic(factor_wide, fwd)
    return ic, summarize(ic), daily_summary(ic)


def by_half(ic_sampled: pd.Series) -> dict[str, dict]:
    out = {}
    for k, g in ic_sampled.groupby(ic_sampled.index.map(
            lambda d: f"{d[:4]}-H{1 if d[5:7] <= '06' else 2}")):
        out[k] = {"ic": round(float(g.mean()), 4), "n": int(len(g))}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    out_path = Path(args.out) if args.out else OUT_PATH

    prices = load_returns()
    panels = build_panels(prices)
    prices_is = prices.loc[:IS_END]
    prices_oos = prices.loc[OOS_START:]
    print(f"行情: {prices.shape[0]} 天 x {prices.shape[1]} 行业 | "
          f"IS {IS_START}~{IS_END} | OOS {OOS_START}~{prices.index.max()}")

    # ---------- 1. IS 筛选 ----------
    is_screen: dict[str, dict[int, dict]] = {}
    for fac in CANDIDATES:
        if fac not in panels:
            print(f"  跳过缺失因子: {fac}")
            continue
        for h in HORIZONS:
            _, s5, daily = ic_stats(panels[fac], prices_is, h)
            if s5 and daily:
                is_screen.setdefault(fac, {})[h] = {"s5": s5, "daily": daily}

    rows = sorted(
        ({"factor": f, "horizon": h, "s5": s["s5"], "daily": s["daily"]}
         for f, hs in is_screen.items() for h, s in hs.items()
         if s["s5"]["ic"] > 0 and s["s5"]["n"] >= MIN_SAMPLED),
        key=lambda r: (r["s5"]["icir"], r["s5"]["ic"]), reverse=True)
    selected = rows[0] if rows else None

    print("\n===== IS 筛选 Top-8（s5 ICIR 降序，IC>0 且 n>=%d）=====" % MIN_SAMPLED)
    print("%-16s %3s %8s %6s %6s %5s %8s" % ("因子", "H", "IC_s5", "ICIR_s5", "正IC", "n", "IC_daily"))
    for r in rows[:8]:
        print("%-16s %3d %8.4f %6.2f %5.0f%% %5d %8.4f" % (
            r["factor"], r["horizon"], r["s5"]["ic"], r["s5"]["icir"],
            r["s5"]["pos_pct"] * 100, r["s5"]["n"], r["daily"]["ic"]))
    if selected:
        print(f"\n>>> IS 选定: {selected['factor']} H{selected['horizon']} "
              f"s5 IC={selected['s5']['ic']:.4f} ICIR={selected['s5']['icir']:.2f} "
              f"daily IC={selected['daily']['ic']:.4f}")

    # ---------- 2. OOS 固定参数评估 ----------
    oos: dict = {"selected": {}, "registered_h20": {}, "chosen_factor_all_h": {}}
    if selected:
        fac, h = selected["factor"], selected["horizon"]
        ic, s5, daily = ic_stats(panels[fac], prices_oos, h)
        if s5 and daily:
            oos["selected"][fac] = {"horizon": h, "s5": s5, "daily": daily,
                                    "by_half": by_half(ic.iloc[::5])}
        for hh in HORIZONS:
            _, sh5, sdaily = ic_stats(panels[fac], prices_oos, hh)
            if sh5 and sdaily:
                oos["chosen_factor_all_h"][str(hh)] = {"s5": sh5, "daily": sdaily}

    for fac in REGISTERED:
        _, s5, daily = ic_stats(panels[fac], prices_oos, 20)
        if s5 and daily:
            oos["registered_h20"][fac] = {"s5": s5, "daily": daily}

    print("\n===== OOS（固定参数）=====")
    if oos["selected"]:
        for fac, info in oos["selected"].items():
            print(f"  选定 {fac} H{info['horizon']}: s5 IC={info['s5']['ic']:.4f} "
                  f"ICIR={info['s5']['icir']:.2f} pos={info['s5']['pos_pct']:.0%} "
                  f"| daily IC={info['daily']['ic']:.4f}")
            print("    by_year:", {k: round(v, 4) for k, v in info["s5"]["by_year"].items()})
            print("    by_half:", info["by_half"])
    print("  注册因子 H20（参考）：")
    print("%-16s %8s %6s %6s %5s %8s" % ("因子", "OOS_IC_s5", "ICIR", "正IC", "n", "OOS_IC_daily"))
    for fac, s in oos["registered_h20"].items():
        print("%-16s %8.4f %6.2f %5.0f%% %5d %8.4f" % (
            fac, s["s5"]["ic"], s["s5"]["icir"], s["s5"]["pos_pct"] * 100,
            s["s5"]["n"], s["daily"]["ic"]))

    # ---------- 3. 注册因子 H20 IS vs OOS 对照 + 全样本相位 spread ----------
    is_vs_oos: dict[str, dict] = {}
    phase_spread: dict[str, float] = {}
    print("\n===== 注册因子 H20：IS vs OOS（s5 / daily 双口径）=====")
    print("%-16s %8s %8s | %8s %8s" % ("因子", "IS_IC_s5", "OOS_IC_s5", "IS_IC_d", "OOS_IC_d"))
    for fac in REGISTERED:
        _, sis5, sid = ic_stats(panels[fac], prices_is, 20)
        _, sos5, sod = ic_stats(panels[fac], prices_oos, 20)
        if sis5 and sid and sos5 and sod:
            is_vs_oos[fac] = {
                "horizon": 20,
                "is_s5": sis5, "oos_s5": sos5,
                "is_daily": sid, "oos_daily": sod,
            }
            print("%-16s %8.4f %8.4f | %8.4f %8.4f" % (
                fac, sis5["ic"], sos5["ic"], sid["ic"], sod["ic"]))
        # 全样本 5 相位 spread（衡量注册口径的相位脆弱性）
        fwd20 = prices.shift(-20) / prices - 1
        ic_full = daily_ic(panels[fac], fwd20)
        if len(ic_full) >= 5:
            vals = [float(ic_full.iloc[k::5].mean()) for k in range(5)]
            phase_spread[fac] = round(max(vals) - min(vals), 4)

    print("\n===== 注册因子 H20 全样本 5 相位采样 spread（相位脆弱性）=====")
    for fac, sp in phase_spread.items():
        print(f"  {fac:<16s} spread={sp:.4f}")

    # ---------- 4. 落盘 ----------
    out = {
        "generated": date.today().isoformat(),
        "universe": "industry",
        "is": {"start": IS_START, "end": IS_END},
        "oos": {"start": OOS_START, "end": str(prices.index.max())},
        "execution_assumption": (
            "fwd = close(t+h)/close(t)-1；信号在 t 收盘生成、t 收盘成交、持有 h 日；"
            "行业研究无基金赎回约束，无 t+1 成交缓冲（与既有行业 IC 口径一致）"),
        "no_lookahead": [
            "因子在 t 只用 <=t 数据；f1/f7 用滚动 252 分位（pct_roll 只用截至 t 的窗口）",
            "全样本分位被禁止（分布泄漏）",
            "截面 rank 组合只用当日截面",
            "IS 收益窗口完整落在 IS 内（t+h <= IS 末）；OOS 收益只用 OOS 内价格",
            "5 日采样去重叠（s5 口径）；daily 口径为日频全用对照",
        ],
        "selection_rule": ("IS 上 s5 ICIR 最高，且 IC>0、采样日 n>=20；"
                           "选定后 (因子, H) 固定到 OOS；daily 口径仅供稳健性对照"),
        "candidates": [f for f in CANDIDATES if f in panels],
        "is_screen": {f: {str(h): s for h, s in hs.items()}
                      for f, hs in is_screen.items()},
        "is_ranking_top": rows[:8],
        "selection": selected,
        "oos_eval": oos,
        "registered_h20_is_vs_oos": is_vs_oos,
        "registered_h20_phase_spread": phase_spread,
        "caveats": [
            "注册因子本身是全样本（含 OOS）选的，其 OOS 数字为参考口径；"
            "干净样本外声明只来自 IS 选定组合",
            "s5 口径对研报稀疏因子（f1_nweight/bull_ratio_llm）相位脆弱：注册值恰在"
            "5 相位采样最高点（见 phase_spread），daily 口径更稳健",
            "OOS 的 2024 只含下半年；2026 只含至数据末；by_half 小样本格（n<=3）仅为噪声",
        ],
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n已保存 -> {out_path}")


if __name__ == "__main__":
    main()
