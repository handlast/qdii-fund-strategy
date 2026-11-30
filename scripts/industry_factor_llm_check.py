"""行业 L3 语义因子 IC 检验：industry_llm 日频聚合 -> THS 行业 -> 截面 Spearman IC。

用法: python scripts/industry_factor_llm_check.py
输出: data/factor/industry_ic/industry_llm_ic.json
"""
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts.industry_factor_check import daily_ic, market_factors, rank_combo, summarize  # noqa: E402
from scripts.industry_factor_mine import load_returns  # noqa: E402

LLM_DIR = ROOT / "data" / "factor" / "daily" / "industry_llm"
MAP_PATH = ROOT / "data" / "reports" / "industry_ths_map.json"
OUT_PATH = ROOT / "data" / "factor" / "industry_ic" / "industry_llm_ic.json"
HORIZONS = (5, 10, 20)


def llm_factors_wide(fill_zero: bool) -> dict[str, pd.DataFrame]:
    """L3 语义因子宽表（date x ths_code）。fill_zero=True 时无研报行业补 0。"""
    code_of = {nm: v["ths_code"] for nm, v in json.loads(
                  MAP_PATH.read_text(encoding="utf-8"))["mapping"].items()}
    rows = []
    for f in sorted(LLM_DIR.glob("*.json")):
        for s in json.loads(f.read_text(encoding="utf-8")).get("sectors", []):
            rows.append(s)
    df = pd.DataFrame(rows)
    df = df[df["industry"].isin(code_of)].copy()
    df["code"] = df["industry"].map(code_of)
    df = df.dropna(subset=["code"]).drop_duplicates(["date", "code"], keep="first")
    wide = {}
    for col in ("n_llm", "bull_count", "bear_count", "low_conf_count",
                "bull_ratio_llm", "net_signal"):
        w = df.set_index(["date", "code"])[col].unstack()
        if fill_zero and col not in ("bull_ratio_llm",):
            w = w.fillna(0)
        wide[col] = w
    return wide


def main():
    prices = load_returns()
    print("行情: %d 天 x %d 行业" % (prices.shape[0], prices.shape[1]))
    mf = market_factors(prices)
    lz = llm_factors_wide(fill_zero=False)
    lz0 = llm_factors_wide(fill_zero=True)
    fwd = {h: prices.shift(-h) / prices - 1 for h in HORIZONS}

    panels = dict(mf)
    panels.update(lz)
    panels.update({("%s_z" % k): v for k, v in lz0.items()})
    panels["rev60"] = -mf["mom_60"]
    panels["rev60_llm_net"] = rank_combo(panels, ["rev60", "net_signal_z"])
    panels["rev60_llm_bull"] = rank_combo(panels, ["rev60", "bull_count_z"])

    results = {}
    print("")
    print("%-18s %3s %7s %6s %5s %7s %7s %7s %7s" % ("因子", "H", "IC", "ICIR", "正IC", "2023", "2024", "2025", "2026"))
    order = ["n_llm_z", "bull_count_z", "bear_count_z", "low_conf_count_z",
             "bull_ratio_llm", "net_signal", "net_signal_z",
             "rev60_llm_net", "rev60_llm_bull"]
    for fac in order:
        if fac not in panels:
            continue
        for h in HORIZONS:
            ic = daily_ic(panels[fac], fwd[h])
            s = summarize(ic)
            if not s:
                continue
            results.setdefault(fac, {})[h] = s
            by = s["by_year"]
            print("%-18s %3d %7.4f %6.2f %5.0f%% %7.4f %7.4f %7.4f %7.4f" % (
                fac, h, s["ic"], s["icir"], s["pos_pct"] * 100,
                by.get("2023", float("nan")), by.get("2024", float("nan")),
                by.get("2025", float("nan")), by.get("2026", float("nan"))))
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print("已保存 -> %s" % OUT_PATH)


if __name__ == "__main__":
    main()
