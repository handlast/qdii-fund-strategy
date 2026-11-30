"""行业因子深度挖掘 v1：基于 2024 归因构造候选因子并做截面 IC 检验。

候选因子（行业级日频，date x ths_code）：
  base         bull_ratio_llm（对照）
  f1_nweight   bull_ratio_llm * log(1+n_llm)        研报数加权
  f2_n2        bull_ratio_llm * (n_llm>=2)          一致看多+研报数门槛
  f3_heat      rank均分(bull_ratio_llm, heat_7d_z)  语义x热力
  f4_chg5      bull_ratio_llm 5日变化               语义变化
  f5_heatrev   -heat_7d_z                           热力反转
  f6_lowrev    -bull_ratio_llm                      低看多（2024 最强层）
  f7_comborev  rev60 + bull_ratio_llm（对照已有）
检验：截面 Spearman IC H=5/10/20，5 日采样，分年度。

用法: python scripts/research_industry_factor_mine2.py
输出: results/research/industry_factor_mine2_ic.json
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts.industry_factor_check import daily_ic  # noqa: E402
from scripts.industry_factor_llm_check import llm_factors_wide  # noqa: E402
from scripts.industry_factor_mine import load_returns  # noqa: E402

HEAT_DIR = ROOT / "data" / "factor" / "daily" / "industry_heat"
MAP_PATH = ROOT / "data" / "reports" / "industry_ths_map.json"
OUT_PATH = ROOT / "results" / "research" / "industry_factor_mine2_ic.json"
HORIZONS = (5, 10, 20)


def heat_wide(fields: tuple[str, ...]) -> dict[str, pd.DataFrame]:
    code_of = {nm: v["ths_code"] for nm, v in json.loads(
        MAP_PATH.read_text(encoding="utf-8"))["mapping"].items()}
    rows = []
    for f in sorted(HEAT_DIR.glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        for s in d.get("sectors", []):
            rows.append(s)
    df = pd.DataFrame(rows)
    df = df[df["industry"].isin(code_of)].copy()
    df["code"] = df["industry"].map(code_of)
    df = df.dropna(subset=["code"]).drop_duplicates(["date", "code"], keep="first")
    out = {}
    for col in fields:
        w = df.set_index(["date", "code"])[col].unstack()
        out[col] = w
    return out


def summarize_ic(ic: pd.Series) -> dict | None:
    if len(ic) == 0:
        return None
    sampled = ic.iloc[::5]
    by_year = {}
    for y, g in sampled.groupby(sampled.index.str[:4]):
        by_year[y] = round(float(g.mean()), 4)
    mean = float(sampled.mean())
    sd = float(sampled.std(ddof=1))
    return {
        "ic": round(mean, 4),
        "icir": round(mean / sd, 3) if sd and sd > 0 else 0.0,
        "n": int(len(sampled)),
        "pos_pct": round(float((sampled > 0).mean()), 3),
        "by_year": by_year,
    }


def pct_roll(s: pd.DataFrame, w: int = 252, minp: int = 60) -> pd.DataFrame:
    """滚动窗口分位（只用截至 t 的数据），逐列、dropna 后放回。"""
    out = s.copy()
    for col in s.columns:
        tmp = s[col].dropna()
        if len(tmp) < minp:
            out[col] = np.nan
            continue
        r = tmp.rolling(w, min_periods=minp).apply(lambda x: (x <= x[-1]).mean(), raw=True)
        out.loc[r.index, col] = r
    return out


def rank_combo(panels: dict, cols: list[str]) -> pd.DataFrame:
    """组合因子：各输入先做滚动分位，再等权平均（修复全样本 rank 泄漏）。"""
    out = None
    for c in cols:
        r = pct_roll(panels[c])
        out = r if out is None else out.add(r, fill_value=0)
    return out / len(cols)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    out_path = Path(args.out) if args.out else OUT_PATH

    prices = load_returns()
    mf = None
    try:
        from scripts.industry_factor_check import market_factors
        mf = market_factors(prices)
    except Exception:
        pass

    l3 = llm_factors_wide(fill_zero=False)
    h = heat_wide(("heat_7d_z", "heat_rank_pct", "report_count"))

    panels = dict(l3)
    panels["heat_7d_z"] = h["heat_7d_z"]
    # 候选
    panels["f1_nweight"] = l3["bull_ratio_llm"] * np.log1p(l3["n_llm"].fillna(0))
    panels["f2_n2"] = l3["bull_ratio_llm"] * (l3["n_llm"].fillna(0) >= 2).astype(float)
    panels["f3_heat"] = rank_combo(panels, ["bull_ratio_llm", "heat_7d_z"])
    chg5 = l3["bull_ratio_llm"].ffill().diff(5)
    panels["f4_chg5"] = chg5
    panels["f5_heatrev"] = -h["heat_7d_z"]
    panels["f6_lowrev"] = -l3["bull_ratio_llm"]
    if mf is not None:
        panels["rev60"] = -mf["mom_60"]
        panels["f7_comborev"] = rank_combo(panels, ["rev60", "bull_ratio_llm"])

    fwd = {h_: prices.shift(-h_) / prices - 1 for h_ in HORIZONS}
    order = ["bull_ratio_llm", "net_signal", "f1_nweight", "f2_n2", "f3_heat",
             "f4_chg5", "f5_heatrev", "f6_lowrev", "f7_comborev"]

    results = {}
    print("\n%-16s %3s %8s %6s %7s %7s %7s %7s" % (
        "因子", "H", "IC", "正率", "2023", "2024", "2025", "2026"))
    for fac in order:
        if fac not in panels:
            continue
        for h_ in HORIZONS:
            ic = daily_ic(panels[fac], fwd[h_])
            s = summarize_ic(ic)
            if not s:
                continue
            results.setdefault(fac, {})[h_] = s
            by = s["by_year"]
            print("%-16s %3d %8.4f %6.0f%% %7.4f %7.4f %7.4f %7.4f" % (
                fac, h_, s["ic"], s["pos_pct"] * 100,
                by.get("2023", float("nan")), by.get("2024", float("nan")),
                by.get("2025", float("nan")), by.get("2026", float("nan"))))
        print()

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print("已保存 -> %s" % out_path)


if __name__ == "__main__":
    main()