"""行业因子 -> 行业基金池 特异性检验 v1。

验证：农业 L3 语义因子（bull_ratio_llm/net_signal）对农业基金池未来净值收益的
时序相关，显著高于对照池（全市场/汽车名称池）；汽车因子反之。

用法: python scripts/research_industry_fund_specificity.py
输出: results/research/industry_fund_specificity.json
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts.research_tfr_a_share_sector_policy import (  # noqa: E402
    NAV_DIR,
    equal_weight_forward_return,
    is_excluded_fund_name,
    load_fund_names,
    load_nav_wide,
    normalize_share_class_name,
)

LLM_DIR = ROOT / "data" / "factor" / "daily" / "industry_llm"
OUT_PATH = ROOT / "results" / "research" / "industry_fund_specificity.json"
HORIZONS = (5, 10, 20)

AGRI_NAMES = ["种植业", "农业综合Ⅱ", "养殖业", "饲料", "农产品加工"]
AUTO_NAMES = ["乘用车", "商用车", "汽车整车", "汽车零部件"]
AGRI_KW = ["农业", "农牧", "养殖", "种业", "畜牧", "粮食", "饲料", "乡村振兴", "大农业"]
AUTO_KW = ["汽车", "整车", "汽配", "智能驾驶"]


def load_industry_factor(industry_names: list[str], col: str) -> pd.Series:
    """目标行业名 col 的日频因子（多行业等权合成）。"""
    rows = {}
    for f in sorted(LLM_DIR.glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        vals = [s[col] for s in d.get("sectors", [])
                if s.get("industry") in industry_names and s.get(col) is not None]
        if vals:
            rows[f.stem] = float(np.mean(vals))
    s = pd.Series(rows, dtype=float)
    s.index = pd.to_datetime(s.index)
    return s.sort_index()


def pool_by_keywords(keywords: list[str], exclude: list[str]) -> list[str]:
    names = load_fund_names(ROOT / "data")
    picked = {}
    for path in sorted(NAV_DIR.glob("*.csv")):
        code = path.stem.zfill(6)
        name = names.get(code, "")
        if not name or is_excluded_fund_name(name):
            continue
        if not any(k in name for k in keywords):
            continue
        if any(k in name for k in exclude):
            continue
        picked.setdefault(normalize_share_class_name(name, code), code)
    return sorted(picked.values())


def time_series_ic(factor: pd.Series, fwd: pd.Series) -> dict:
    df = pd.concat([factor.rename("f"), fwd.rename("r")], axis=1).dropna()
    if len(df) < 40:
        return {}
    sampled = df.iloc[::5]
    rho = sampled["f"].corr(sampled["r"], method="spearman")
    by_year = {str(y): round(float(g["f"].corr(g["r"], method="spearman")), 4)
               for y, g in sampled.groupby(sampled.index.year)}
    ranks = df.rank()
    roll = ranks["f"].rolling(60).corr(ranks["r"]).dropna()
    return {
        "ic": round(float(rho), 4),
        "n": int(len(sampled)),
        "roll_ic_mean": round(float(roll.mean()), 4),
        "roll_pos_pct": round(float((roll > 0).mean()), 3),
        "by_year": by_year,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    out_path = Path(args.out) if args.out else OUT_PATH

    agri_pool = pool_by_keywords(AGRI_KW, ["港股", "香港"])
    auto_pool = pool_by_keywords(AUTO_KW, [])
    all_codes = sorted(p.stem.zfill(6) for p in NAV_DIR.glob("*.csv"))
    print("池子规模: 农业 %d | 汽车 %d | 全市场 %d" % (len(agri_pool), len(auto_pool), len(all_codes)))

    navs = {
        "agri": load_nav_wide(NAV_DIR, agri_pool),
        "auto": load_nav_wide(NAV_DIR, auto_pool),
        "market": load_nav_wide(NAV_DIR, all_codes),
    }
    fwds = {pn: {h: equal_weight_forward_return(nv, h)[0] for h in HORIZONS}
            for pn, nv in navs.items()}

    factor_sets = {
        "agri_bull": load_industry_factor(AGRI_NAMES, "bull_ratio_llm"),
        "agri_net": load_industry_factor(AGRI_NAMES, "net_signal"),
        "auto_bull": load_industry_factor(AUTO_NAMES, "bull_ratio_llm"),
        "auto_net": load_industry_factor(AUTO_NAMES, "net_signal"),
    }
    print("因子覆盖: " + ", ".join("%s n=%d %s..%s" % (k, len(v), v.index.min().date(), v.index.max().date())
                                    for k, v in factor_sets.items()))

    results = {}
    print("\n%-12s %-10s %3s %8s %8s %8s %7s" % ("因子", "池", "H", "IC", "roll", "正率", "n"))
    for fname, fac in factor_sets.items():
        for pname, fw in fwds.items():
            for h in HORIZONS:
                ic = time_series_ic(fac, fw[h])
                if not ic:
                    continue
                results.setdefault(fname, {})[pname + "_" + str(h)] = ic
                print("%-12s %-10s %3d %8.4f %8.4f %7.0f%% %7d" % (
                    fname, pname, h, ic["ic"], ic["roll_ic_mean"],
                    ic["roll_pos_pct"] * 100, ic["n"]))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n已保存 -> %s" % out_path)


if __name__ == "__main__":
    main()
