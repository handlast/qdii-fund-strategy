"""基金端：因子 x 持仓行业暴露 打分 IC 检验 v1。

用 B 档拉取的基金行业配置（证监会大类，季度披露）把 THS 行业因子
聚合到大类，基金打分 = Σ 大类暴露% × 大类因子(日频)。
检验基金截面 Spearman IC：动态打分 vs 静态暴露（对照）。

用法: python scripts/research_fund_exposure_score.py
输出: results/research/fund_exposure_score_ic.json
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
from scripts.research_industry_rotation_etf import load_nav_wide_acc  # noqa: E402
from scripts.research_tfr_a_share_sector_policy import NAV_DIR  # noqa: E402

ALLOC_PATH = ROOT / "data" / "research" / "fund_industry_allocation.json"
OUT_PATH = ROOT / "results" / "research" / "fund_exposure_score_ic.json"
HORIZONS = (5, 10, 20)

# 证监会大类(关键词) -> THS 行业代码
SECTOR_MAP = {
    "农、林、牧、渔业": ["881101", "881102", "881103"],
    "金融业": ["881155", "881156", "881157"],
    "房地产业": ["881153"],
    "采矿业": ["881105", "881107", "881112", "881168"],
    "信息传输、软件和信息技术服务业": ["881129", "881130", "881164", "881275"],
    "电力、热力、燃气及水生产和供应业": ["881145"],
    "批发和零售业": ["881158"],
    "交通运输、仓储和邮政业": ["881148", "881152"],
    "建筑业": ["881116"],
    "水利、环境和公共设施管理业": ["881284"],
    "租赁和商务服务业": ["881159"],
    "住宿和餐饮业": ["881160"],
    "文化、体育和娱乐业": ["881164", "881275"],
}


def match_sector(name: str) -> str | None:
    for k in SECTOR_MAP:
        if k.split("、")[0] in name or name in k:
            return k
    return None


def aggregate_factor(wide: pd.DataFrame, codes: list[str]) -> pd.Series:
    sub = wide[[c for c in codes if c in wide.columns]]
    if sub.empty:
        return pd.Series(dtype=float)
    return sub.mean(axis=1, skipna=True)


def cross_sectional_ic(score: pd.DataFrame, fwd: pd.DataFrame) -> dict:
    idx = score.index.intersection(fwd.index)
    cols = score.columns.intersection(fwd.columns)
    s, r = score.loc[idx, cols], fwd.loc[idx, cols]
    ics = {}
    for d in idx:
        x = s.loc[d].to_numpy(dtype=float)
        y = r.loc[d].to_numpy(dtype=float)
        m = ~(np.isnan(x) | np.isnan(y))
        if m.sum() < 8:
            continue
        rx = np.argsort(np.argsort(x[m]))
        ry = np.argsort(np.argsort(y[m]))
        if rx.std() == 0 or ry.std() == 0:
            continue
        ics[d] = float(np.corrcoef(rx, ry)[0, 1])
    ser = pd.Series(ics).sort_index()
    if len(ser) < 40:
        return {}
    sampled = ser.iloc[::5]
    return {
        "ic": round(float(sampled.mean()), 4),
        "n": int(len(sampled)),
        "pos_pct": round(float((sampled > 0).mean()), 3),
        "by_year": {str(y): round(float(g.mean()), 4)
                    for y, g in sampled.groupby(sampled.index.year)},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    out_path = Path(args.out) if args.out else OUT_PATH

    alloc = json.loads(ALLOC_PATH.read_text(encoding="utf-8"))
    recs = {c: r for c, r in alloc.items() if r.get("rows")}
    print("有行业配置基金: %d 只" % len(recs))

    panels = llm_factors_wide(fill_zero=False)
    fac = panels["bull_ratio_llm"]
    fac.index = pd.to_datetime(fac.index)

    # 大类因子（日频）
    sector_factor = {}
    for k, codes in SECTOR_MAP.items():
        sf = aggregate_factor(fac, codes)
        if len(sf.dropna()) > 100:
            sector_factor[k] = sf
    print("大类因子可用: %d 个" % len(sector_factor))

    # 基金：大类暴露 + 动态打分 + 静态暴露
    exposure = {}
    score_rows = {}
    static_rows = {}
    for code, rec in recs.items():
        ex = {}
        for row in rec["rows"]:
            name = str(row.get("行业类别", ""))
            k = match_sector(name)
            if k:
                ex[k] = ex.get(k, 0.0) + float(row.get("占净值比例", 0) or 0)
        exposure[code] = ex
        if not ex:
            continue
        parts = [ex[k] for k in ex if k in sector_factor]
        if not parts:
            continue
        dyn = pd.concat([ex[k] * sector_factor[k].rename(k) for k in ex if k in sector_factor], axis=1).sum(axis=1, min_count=1)
        stat = pd.Series(sum(ex.values()), index=fac.index, dtype=float)  # 总可映射暴露（静态）
        score_rows[code] = dyn
        static_rows[code] = stat
    if not score_rows:
        print("无基金可打分")
        return
    score = pd.DataFrame(score_rows).sort_index()
    stat = pd.DataFrame(static_rows).sort_index()
    print("打分基金: %d 只 | 打分天数: %d" % (score.shape[1], len(score)))

    nav_wide = load_nav_wide_acc(NAV_DIR, list(score.columns))
    nav_wide = nav_wide[nav_wide.index >= "2023-01-01"]
    fwd = {h: nav_wide.shift(-h) / nav_wide - 1 for h in HORIZONS}
    print("净值面板: %d 天 x %d 只" % (nav_wide.shape[0], nav_wide.shape[1]))

    results = {"scores": {c: exposure.get(c, {}) for c in score.columns}}
    print("\n%-16s %3s %8s %6s %8s" % ("打分", "H", "IC", "正率", "n"))
    for h in HORIZONS:
        ic_dyn = cross_sectional_ic(score, fwd[h])
        ic_sta = cross_sectional_ic(stat, fwd[h])
        results.setdefault("dynamic", {})["h%d" % h] = ic_dyn
        results.setdefault("static_exposure", {})["h%d" % h] = ic_sta
        print("%-16s %3d %8.4f %6.0f%% %6d   (静态暴露对照 %+.4f)" % (
            "dynamic", h, ic_dyn.get("ic", float("nan")),
            ic_dyn.get("pos_pct", 0) * 100, ic_dyn.get("n", 0),
            ic_sta.get("ic", float("nan"))))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n已保存 -> %s" % out_path)


if __name__ == "__main__":
    main()