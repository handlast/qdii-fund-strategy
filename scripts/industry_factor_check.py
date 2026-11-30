"""行业因子第二轮检验：分年度 IC 稳定性 + 研报因子补 0 重测 + 反转组合初探。

用法: python scripts/industry_factor_check.py
输出: data/factor/industry_ic/industry_factor_check.json
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts.industry_factor_mine import load_heat_by_name, load_returns  # noqa: E402

OUT_PATH = ROOT / "data" / "factor" / "industry_ic" / "industry_factor_check.json"
HORIZONS = (5, 10, 20)


def market_factors(prices):
    ret = prices.pct_change(fill_method=None)
    fac = {"mom_5": prices.pct_change(5, fill_method=None),
           "mom_10": prices.pct_change(10, fill_method=None),
           "mom_20": prices.pct_change(20, fill_method=None),
           "mom_60": prices.pct_change(60, fill_method=None),
           "mom_rev_1": ret,
           "vol_20": ret.rolling(20).std(),
           "vol_60": ret.rolling(60).std()}
    amt = {}
    for f in (ROOT / "data" / "raw" / "market" / "industry_ths").glob("*.csv"):
        df = pd.read_csv(f)
        amt[f.stem] = df.set_index("date")["amount"]
    amt_panel = pd.DataFrame(amt).sort_index()
    fac["amount_ratio_5"] = amt_panel.rolling(5).mean() / amt_panel.rolling(60).mean()
    return fac


def heat_factors_wide(fill_zero):
    """研报热力宽表（date x code）。fill_zero=True 时无研报行业补 0。"""
    map_path = ROOT / "data" / "reports" / "industry_ths_map.json"
    code_of = {nm: v["ths_code"] for nm, v in json.loads(map_path.read_text(encoding="utf-8"))["mapping"].items()}
    heat = load_heat_by_name()
    heat = heat[heat["industry"].isin(code_of)].copy()
    heat["code"] = heat["industry"].map(code_of)
    heat = heat.dropna(subset=["code"]).drop_duplicates(["date", "code"], keep="first")
    wide = {}
    for col in ("report_count", "org_count", "kw_net", "new_coverage_count",
                "deep_count", "heat_30d", "heat_7d_z", "bull_ratio"):
        w = heat.set_index(["date", "code"])[col].unstack()
        if fill_zero and col != "bull_ratio":
            w = w.fillna(0)
        wide[col] = w
    return wide


def daily_ic(factor_wide, fwd):
    """逐日截面 Spearman IC（>=8 个有效行业）。"""
    idx = factor_wide.index.intersection(fwd.index)
    cols = factor_wide.columns.intersection(fwd.columns)
    f = factor_wide.loc[idx, cols]
    r = fwd.loc[idx, cols]
    out = {}
    for d in idx:
        fv = f.loc[d].to_numpy(dtype=float)
        rv = r.loc[d].to_numpy(dtype=float)
        mask = ~(np.isnan(fv) | np.isnan(rv))
        if mask.sum() < 8:
            continue
        xs, ys = fv[mask], rv[mask]
        rx = np.argsort(np.argsort(xs))
        ry = np.argsort(np.argsort(ys))
        if rx.std() == 0 or ry.std() == 0:
            continue
        out[d] = float(np.corrcoef(rx, ry)[0, 1])
    return pd.Series(out).sort_index()


def summarize(ic):
    if len(ic) == 0:
        return None
    sampled = ic.iloc[::5]  # 5 日采样去重叠
    mean = float(sampled.mean())
    sd = float(sampled.std(ddof=1))
    return {"ic": round(mean, 4),
            "icir": round(mean / sd, 3) if sd and sd > 0 else 0.0,
            "pos_pct": round(float((sampled > 0).mean()), 3),
            "n": int(len(sampled)),
            "by_year": {str(y): round(float(g.mean()), 4)
                        for y, g in sampled.groupby(sampled.index.str[:4])}}


def rank_combo(panels, names):
    """截面 rank 等权平均组合因子。"""
    parts = []
    for nm in names:
        parts.append(panels[nm].rank(axis=1, pct=True))
    return sum(parts) / len(parts)


def main():
    prices = load_returns()
    print(f"行情: {prices.shape[0]} 天 x {prices.shape[1]} 行业")
    mf = market_factors(prices)
    hz = heat_factors_wide(fill_zero=False)
    hz0 = heat_factors_wide(fill_zero=True)
    fwd = {h: prices.shift(-h) / prices - 1 for h in HORIZONS}

    panels = dict(mf)
    panels.update(hz)
    panels.update({f"{k}_z": v for k, v in hz0.items()})
    panels["rev60"] = -mf["mom_60"]
    panels["rev_amt"] = -mf["amount_ratio_5"]
    panels["rev60_kw"] = rank_combo(panels, ["rev60", "kw_net_z"])
    panels["rev60_org"] = rank_combo(panels, ["rev60", "org_count_z"])
    panels["rev60_deep"] = rank_combo(panels, ["rev60", "deep_count_z"])
    panels["rev60_heat"] = rank_combo(panels, ["rev60", "heat_7d_z_z"])

    results = {}
    print(f"\n{'因子':<16} {'H':>3} {'IC':>7} {'ICIR':>6} {'正IC':>5} "
          f"{'2023':>7} {'2024':>7} {'2025':>7} {'2026':>7}")
    order = ["mom_20", "mom_60", "rev60", "amount_ratio_5", "rev_amt",
             "report_count_z", "org_count_z", "kw_net_z", "new_coverage_count_z",
             "deep_count_z", "heat_30d_z", "heat_7d_z_z", "bull_ratio_z",
             "rev60_kw", "rev60_org", "rev60_deep", "rev60_heat"]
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
            print(f"{fac:<16} {h:>3} {s['ic']:>7.4f} {s['icir']:>6.2f} {s['pos_pct']:>5.0%} "
                  f"{by.get('2023', float('nan')):>7.4f} {by.get('2024', float('nan')):>7.4f} "
                  f"{by.get('2025', float('nan')):>7.4f} {by.get('2026', float('nan')):>7.4f}")
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n已保存 -> {OUT_PATH}")


if __name__ == "__main__":
    main()
