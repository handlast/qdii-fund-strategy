"""行业 L3 语义因子 -> THS 行业指数 特异性检验 v1 (A 档)。

验证：农业因子对农业行业指数未来收益的时序相关，显著高于对照
（汽车行业指数、全行业等权）；汽车因子反之。
因子口径与 research_industry_fund_specificity.py 完全一致
（按行业名等权合成 bull_ratio_llm / net_signal）。

用法: python scripts/research_industry_factor_specificity.py
输出: results/research/industry_factor_specificity.json
"""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts.industry_factor_mine import load_returns  # noqa: E402
from scripts.research_industry_fund_specificity import (  # noqa: E402
    AGRI_NAMES,
    AUTO_NAMES,
    load_industry_factor,
    time_series_ic,
)

OUT_PATH = ROOT / "results" / "research" / "industry_factor_specificity.json"
HORIZONS = (5, 10, 20)

# 行业名(LLM) -> ths_code（与 data/reports/industry_ths_map.json 一致）
AGRI_CODES = ["881101", "881102", "881103"]  # 种植业/农业综合II -> 881101, 养殖业, 饲料/农产品加工
AUTO_CODES = ["881125", "881126"]            # 乘用车/商用车/汽车整车 -> 881125, 汽车零部件


def equal_weight_index_return(prices: pd.DataFrame, codes: list[str],
                              horizon: int) -> pd.Series:
    """组内 ths 指数等权未来 horizon 日收益（与基金等权口径一致）。"""
    sub = prices[[c for c in codes if c in prices.columns]]
    panel = sub.shift(-horizon) / sub - 1.0
    return panel.mean(axis=1, skipna=True).sort_index()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    out_path = Path(args.out) if args.out else OUT_PATH

    prices = load_returns()
    prices.index = pd.to_datetime(prices.index)
    print("行情: %d 天 x %d 行业 (%s .. %s)" % (
        prices.shape[0], prices.shape[1], prices.index.min().date(), prices.index.max().date()))

    factors = {
        "agri_bull": load_industry_factor(AGRI_NAMES, "bull_ratio_llm"),
        "agri_net": load_industry_factor(AGRI_NAMES, "net_signal"),
        "auto_bull": load_industry_factor(AUTO_NAMES, "bull_ratio_llm"),
        "auto_net": load_industry_factor(AUTO_NAMES, "net_signal"),
    }
    print("因子覆盖: " + ", ".join("%s n=%d %s..%s" % (
        k, len(v), v.index.min().date(), v.index.max().date())
        for k, v in factors.items()))

    indices = {"agri": AGRI_CODES, "auto": AUTO_CODES,
               "market": sorted(prices.columns)}
    fwd = {iname: {h: equal_weight_index_return(prices, codes, h)
                   for h in HORIZONS}
           for iname, codes in indices.items()}

    results = {}
    print("\n%-12s %-8s %3s %8s %8s %7s" % ("因子", "指数", "H", "IC", "roll", "正率"))
    for fname, fac in factors.items():
        for iname, fw in fwd.items():
            for h in HORIZONS:
                ic = time_series_ic(fac, fw[h])
                if not ic:
                    continue
                results.setdefault(fname, {})[iname + "_" + str(h)] = ic
                print("%-12s %-8s %3d %8.4f %8.4f %6.0f%%" % (
                    fname, iname, h, ic["ic"], ic["roll_ic_mean"],
                    ic["roll_pos_pct"] * 100))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=1),
                        encoding="utf-8")
    print("\n已保存 -> %s" % out_path)


if __name__ == "__main__":
    main()