"""L4 双源对齐检验 v1：政策强度 x 研报语义（农业个案）。

政策侧仅农业农村部有数据（2024-01 起），故对齐在农业行业上做：
- 政策强度 = 每日农业政策条数，滚动 7 日均值
- 研报语义 = 农业 bull_ratio_llm / net_signal（881101/102/103 等权）
- 目标 = 农业行业指数未来 H 日收益（881101/102/103 等权）
检验单源 vs 双源合并（rank 平均）的时序 IC。

用法: python scripts/research_l4_policy_report_align.py
输出: results/research/l4_policy_report_align.json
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
from scripts.research_industry_fund_specificity import time_series_ic  # noqa: E402

POLICY_PATH = ROOT / "data" / "raw" / "policy" / "official" / "official_policy_candidates.v1.jsonl"
OUT_PATH = ROOT / "results" / "research" / "l4_policy_report_align.json"
HORIZONS = (5, 10, 20)
AGRI_CODES = ["881101", "881102", "881103"]
AGRI_FACTOR_NAMES = ["种植业", "农业综合Ⅱ", "养殖业", "饲料", "农产品加工"]


def policy_intensity() -> pd.Series:
    rows = []
    for line in POLICY_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if r.get("issuer") == "农业农村部" and r.get("published_at"):
            rows.append(r["published_at"])
    s = pd.Series(1, index=pd.to_datetime(pd.Index(rows))).sort_index()
    daily = s.groupby(s.index.normalize()).sum()
    daily = daily.reindex(pd.date_range(daily.index.min(), daily.index.max(), freq="D")).fillna(0)
    return daily.rolling(7, min_periods=1).mean()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    out_path = Path(args.out) if args.out else OUT_PATH

    prices = load_returns()
    prices.index = pd.to_datetime(prices.index)
    sub = prices[[c for c in AGRI_CODES if c in prices.columns]]
    ret = sub.pct_change(fill_method=None).mean(axis=1, skipna=True)

    panels = llm_factors_wide(fill_zero=False)
    fac = panels["bull_ratio_llm"]
    fac.index = pd.to_datetime(fac.index)
    agri_fac = fac[[c for c in AGRI_CODES if c in fac.columns]].mean(axis=1, skipna=True)

    pol = policy_intensity()
    print("政策强度: %d 天 (%s .. %s)" % (len(pol), pol.index.min().date(), pol.index.max().date()))

    fwd = {h: sub.shift(-h).mean(axis=1, skipna=True) / sub.mean(axis=1, skipna=True) - 1 for h in HORIZONS}
    fwd = {h: (sub.shift(-h) / sub - 1).mean(axis=1, skipna=True) for h in HORIZONS}

    # 双源合并：因子值 rank 平均（各自 0-1 归一化后平均）
    def norm01(s: pd.Series) -> pd.Series:
        lo, hi = s.min(), s.max()
        return (s - lo) / (hi - lo) if hi > lo else s * 0

    pol_f = pol.reindex(fac.index).ffill()
    combo = 0.5 * norm01(pol_f) + 0.5 * norm01(agri_fac)
    combo_diff = norm01(pol_f) - norm01(agri_fac)
    combo_prod = norm01(pol_f) * norm01(agri_fac)

    signals = {"policy_7d": pol, "report_llm": agri_fac, "combo_50_50": combo,
               "combo_diff": combo_diff, "combo_prod": combo_prod}
    results = {}
    print("\n%-14s %3s %8s %8s %7s" % ("信号", "H", "IC", "roll", "正率"))
    for sname, sig in signals.items():
        for h in HORIZONS:
            ic = time_series_ic(sig, fwd[h])
            if not ic:
                continue
            results.setdefault(sname, {})["h%d" % h] = ic
            print("%-14s %3d %8.4f %8.4f %6.0f%%" % (
                sname, h, ic["ic"], ic["roll_ic_mean"], ic["roll_pos_pct"] * 100))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n已保存 -> %s" % out_path)


if __name__ == "__main__":
    main()