"""行业因子特异性 结论性下钻 v2（研究级，严格 T+1，无未来函数）。

基于 research_industry_fund_ic_specificity 的口径全量重算（NAV 已刷新至最新），
并补充统计检验，回答：行业因子是否"自动识别"对应行业基金？

1. cross 矩阵扩展到 H5/H10/H20 x base/f7/f1（原版只持久化 H10）；
2. 行业级配对检验：own vs other(行均值) / own vs market
   （配对 t / Wilcoxon 符号秩 / 符号检验 / own>other 占比）；
3. 行内分位命中率：own IC 在自身因子行（60 个行业池）中的 top10/top25/bottom25
   占比（二项检验，原假设 10%/25%/25%）；
4. 正 IC 占比（own / other / market）；
5. 分年（2023-2026）own / other / market 均值（other 为逐对逐年 IC 的行均值）；
6. 对照随机基线 |IC| p95（基金级 H20，仅参考，非行业池口径）。

输出: results/research/industry_fund_ic_specificity_drill.json
"""
from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import warnings

warnings.filterwarnings("ignore", category=RuntimeWarning)
warnings.filterwarnings("ignore", category=UserWarning)

from scripts.research_industry_fund_ic_specificity import (  # noqa: E402
    HORIZONS,
    MIN_FACTOR_DAYS,
    POOL_PATH,
    GLOBAL_EXCLUDE,
    need_funds,
    rc,
    strict_pool_forward,
    time_series_ic,
    ts_ic,
)
from scripts.industry_factor_check import market_factors  # noqa: E402
from scripts.industry_factor_llm_check import llm_factors_wide  # noqa: E402
from scripts.industry_factor_mine import load_returns  # noqa: E402
from scripts.research_industry_rotation_etf import load_nav_wide_acc  # noqa: E402
from scripts.research_tfr_a_share_sector_policy import (  # noqa: E402
    NAV_DIR,
    count_csv_rows,
    load_fund_names,
)

OUT_PATH = ROOT / "results" / "research" / "industry_fund_ic_specificity_drill.json"
RANDOM_BASELINE = ROOT / "data" / "factor" / "random" / "random_factor_baseline_2026-08-17.json"
TOP_SHOW = 5


def ic_by_year(factor: pd.Series, fwd: pd.Series) -> dict[str, float] | None:
    """分年 Spearman IC（5 日采样，与原版 time_series_ic 分年口径一致）。"""
    df = pd.concat([factor.rename("f"), fwd.rename("r")], axis=1).dropna()
    if len(df) < 40:
        return None
    sampled = df.iloc[::5]
    out: dict[str, float] = {}
    for y, g in sampled.groupby(sampled.index.year):
        v = g["f"].corr(g["r"], method="spearman")
        if not math.isnan(v):
            out[str(y)] = float(v)
    return out


def pairs_stats(a: list[float], b: list[float], label: str) -> dict[str, Any]:
    """行业级配对检验：own vs other/market。"""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    mask = ~(np.isnan(a) | np.isnan(b))
    a, b = a[mask], b[mask]
    n = int(len(a))
    if n < 3:
        return {"label": label, "n": n, "note": "样本不足"}
    diff = a - b
    n_gt = int((diff > 0).sum())
    n_lt = int((diff < 0).sum())
    n_ties = n - n_gt - n_lt
    gt_pct = round(float(n_gt / n), 4) if n else None

    t_p = None
    if n >= 3 and float(np.std(diff, ddof=1)) > 1e-12:
        t_p = float(stats.ttest_rel(a, b).pvalue)
    wilcoxon_p = None
    try:
        w = stats.wilcoxon(diff, zero_method="wilcox")
        wilcoxon_p = float(w.pvalue)
    except (ValueError, ZeroDivisionError):
        wilcoxon_p = 1.0 if n_ties == n else None
    sign_p = None
    if n_gt + n_lt > 0:
        sign_p = float(stats.binomtest(n_gt, n_gt + n_lt, 0.5, alternative="two-sided").pvalue)
    return {
        "label": label,
        "n": n,
        "own_mean": round(float(a.mean()), 4),
        "other_mean": round(float(b.mean()), 4),
        "mean_diff": round(float(diff.mean()), 4),
        "own_gt_pct": gt_pct,
        "n_gt": n_gt,
        "n_ties": n_ties,
        "t_p": None if t_p is None else round(t_p, 4),
        "wilcoxon_p": None if wilcoxon_p is None else round(wilcoxon_p, 4),
        "sign_p": None if sign_p is None else round(sign_p, 4),
    }


def row_quantile_stats(own: list[float], rows: list[dict], n_expected: int) -> dict[str, Any]:
    """own IC 在自身行（含 own）中的分位命中率 + 二项检验。"""
    hits10 = hits25 = bottom25 = 0
    n_ok = 0
    for o, r in zip(own, rows):
        vals = [v for v in r.values() if v is not None and not math.isnan(v)]
        if not vals or o is None or math.isnan(o):
            continue
        n_ok += 1
        frac_below = float(sum(1 for v in vals if v < o)) / len(vals)
        if frac_below >= 0.9:
            hits10 += 1
        if frac_below >= 0.75:
            hits25 += 1
        if frac_below <= 0.25:
            bottom25 += 1
    out: dict[str, Any] = {"n": n_ok}
    for key, hits, null_p in (
        ("top10", hits10, 0.10),
        ("top25", hits25, 0.25),
        ("bottom25", bottom25, 0.25),
    ):
        pct = round(hits / n_ok, 4) if n_ok else None
        p = None
        if n_ok:
            p = float(stats.binomtest(hits, n_ok, null_p, alternative="greater").pvalue)
        out[key] = {"hits": hits, "pct": pct, "null_p": null_p, "binom_p": None if p is None else round(p, 4)}
    return out


def main() -> None:
    t0 = time.time()
    ths = json.loads((ROOT / "data" / "reports" / "ths_industry_list.json").read_text(encoding="utf-8"))["industries"]
    pools = json.loads(POOL_PATH.read_text(encoding="utf-8"))
    names = load_fund_names(ROOT / "data")

    panels = llm_factors_wide(fill_zero=False)
    for k in panels:
        panels[k].index = pd.to_datetime(panels[k].index)
    prices = load_returns()
    prices.index = pd.to_datetime(prices.index)
    rev60 = -market_factors(prices)["mom_60"]
    rev60.index = pd.to_datetime(rev60.index)
    bull = panels["bull_ratio_llm"]
    f7 = rc(rev60, bull)
    f1 = bull * np.log1p(panels["n_llm"].fillna(0))
    factors = {"base": bull, "f7": f7, "f1": f1}

    pool_of = {c: pools[c]["funds"] for c in pools if pools[c]["funds"]}
    all_pool_codes = sorted({c for cs in pool_of.values() for c in cs})
    rows_by_code = {p.stem.zfill(6): count_csv_rows(p) for p in NAV_DIR.glob("*.csv")}
    market_codes = sorted(
        c for c, n in rows_by_code.items()
        if n >= 250 and (not names.get(c) or not any(k in names[c] for k in GLOBAL_EXCLUDE))
    )

    nav_all = load_nav_wide_acc(NAV_DIR, sorted(set(all_pool_codes + market_codes)))
    print("净值面板: %s ~ %s x %d 基金" % (nav_all.index.min().date(), nav_all.index.max().date(), nav_all.shape[1]))

    fwd_of = {}
    for c, codes in pool_of.items():
        fwd_of[c] = {h: strict_pool_forward(nav_all[list(codes)].dropna(axis=1, how="all"), h) for h in HORIZONS}
    fwd_market = {h: strict_pool_forward(nav_all[market_codes], h) for h in HORIZONS}

    use_codes = [c for c in pool_of if c in bull and bull[c].dropna().shape[0] >= MIN_FACTOR_DAYS]
    use_codes.sort()
    print("IC 检验行业: %d" % len(use_codes))

    # 对角 + 全市场对照（含分年）
    diag = {}
    for fname, fac in factors.items():
        diag[fname] = {}
        for c in use_codes:
            row = {}
            for h in HORIZONS:
                ic = time_series_ic(fac[c], fwd_of[c][h])
                if ic:
                    row["own_%d" % h] = ic
                icm = time_series_ic(fac[c], fwd_market[h])
                if icm:
                    row["market_%d" % h] = icm
            diag[fname][c] = row

    # 交叉矩阵（全 H） + 逐对逐年 IC（other 分年用）
    cross: dict[str, dict[int, dict[str, dict[str, float | None]]]] = {}
    other_by_year: dict[str, dict[int, dict[str, dict[str, float]]]] = {}
    for fname, fac in factors.items():
        cross[fname] = {}
        other_by_year[fname] = {}
        for h in HORIZONS:
            cross[fname][h] = {}
            other_by_year[fname][h] = {}
            for i in use_codes:
                row = {}
                for j in use_codes:
                    v = ts_ic(fac[i], fwd_of[j][h])
                    row[j] = v if not math.isnan(v) else None
                cross[fname][h][i] = row
                ysum: dict[str, float] = {}
                ycnt: dict[str, int] = {}
                for j in use_codes:
                    if j == i:
                        continue
                    by = ic_by_year(fac[i], fwd_of[j][h])
                    if not by:
                        continue
                    for y, v in by.items():
                        ysum[y] = ysum.get(y, 0.0) + v
                        ycnt[y] = ycnt.get(y, 0) + 1
                other_by_year[fname][h][i] = {
                    y: round(ysum[y] / ycnt[y], 4) if ycnt[y] else None for y in ysum
                }
            print("  [%s H%d] cross 完成 (%.0fs)" % (fname, h, time.time() - t0))

    # 随机基线（基金级 H20，仅参考）
    baseline_p95 = None
    try:
        bl = json.loads(RANDOM_BASELINE.read_text(encoding="utf-8"))
        baseline_p95 = bl["random_dist"]["p95"]
    except Exception:
        baseline_p95 = None

    # 统计
    results: dict[str, Any] = {}
    by_year_out: dict[str, Any] = {}
    highlights: dict[str, Any] = {}
    for fname in factors:
        results[fname] = {}
        by_year_out[fname] = {}
        highlights[fname] = {}
        for h in HORIZONS:
            own, other, market, rows = [], [], [], []
            for i in use_codes:
                d = diag[fname][i]
                o = d.get("own_%d" % h, {}).get("ic")
                m = d.get("market_%d" % h, {}).get("ic")
                row = cross[fname][h][i]
                vals = [v for v in row.values() if v is not None]
                om = float(np.mean(vals)) if vals else float("nan")
                own.append(o if o is not None else float("nan"))
                market.append(m if m is not None else float("nan"))
                other.append(om)
                rows.append(row)
            cells = {
                "own_vs_other": pairs_stats(own, other, "own vs other"),
                "own_vs_market": pairs_stats(own, market, "own vs market"),
                "row_quantile": row_quantile_stats(own, rows, len(use_codes)),
            }
            ok = [o for o in own if not math.isnan(o)]
            ok_other = [o for o in other if not math.isnan(o)]
            ok_market = [m for m in market if not math.isnan(m)]
            cells["pos_pct"] = {
                "own": round(float(np.mean([o > 0 for o in ok])), 4) if ok else None,
                "other": round(float(np.mean([o > 0 for o in ok_other])), 4) if ok_other else None,
                "market": round(float(np.mean([o > 0 for o in ok_market])), 4) if ok_market else None,
            }
            if baseline_p95:
                beyond = [abs(o) > baseline_p95 for o in ok]
                cells["beyond_random_p95"] = {
                    "p95_abs_ic": baseline_p95,
                    "own_beyond_pct": round(float(np.mean(beyond)), 4) if ok else None,
                    "note": "基金级 H20 随机基线，仅参考",
                }
            # 分年
            oy: dict[str, list[float]] = {}
            my: dict[str, list[float]] = {}
            oth: dict[str, list[float]] = {}
            for i in use_codes:
                d = diag[fname][i]
                for y, v in d.get("own_%d" % h, {}).get("by_year", {}).items():
                    if v is not None and not math.isnan(v):
                        oy.setdefault(y, []).append(v)
                for y, v in d.get("market_%d" % h, {}).get("by_year", {}).items():
                    if v is not None and not math.isnan(v):
                        my.setdefault(y, []).append(v)
                for y, v in other_by_year[fname][h][i].items():
                    if v is not None:
                        oth.setdefault(y, []).append(v)
            by_year_out[fname][str(h)] = {
                "own": {y: round(float(np.mean(vs)), 4) for y, vs in sorted(oy.items()) if vs},
                "other": {y: round(float(np.mean(vs)), 4) for y, vs in sorted(oth.items()) if vs},
                "market": {y: round(float(np.mean(vs)), 4) for y, vs in sorted(my.items()) if vs},
            }
            # 亮点：own - other 最大的行业
            diffs = []
            for i in use_codes:
                o = diag[fname][i].get("own_%d" % h, {}).get("ic")
                vals = [v for v in cross[fname][h][i].values() if v is not None]
                om = float(np.mean(vals)) if vals else float("nan")
                if o is not None and not math.isnan(om):
                    diffs.append((i, o - om, o, om))
            diffs.sort(key=lambda x: x[1], reverse=True)
            highlights[fname][str(h)] = [
                {"industry": i, "name": ths.get(i, i), "own": round(o, 4), "other": round(om, 4), "diff": round(d, 4)}
                for i, d, o, om in diffs[:TOP_SHOW]
            ]
            results[fname][str(h)] = cells

    # 结论
    sig_oo = sig_om = 0
    sig_oo_bonf = sig_om_bonf = 0
    n_cells = 0
    for fname in factors:
        for h in HORIZONS:
            n_cells += 1
            c = results[fname][str(h)]
            cell_oo = cell_om = 1.0
            for key in ("wilcoxon_p", "sign_p"):
                p = c["own_vs_other"].get(key)
                if p is not None and p < 0.05:
                    sig_oo += 1
                if p is not None:
                    cell_oo = min(cell_oo, p)
            for key in ("wilcoxon_p", "sign_p"):
                p = c["own_vs_market"].get(key)
                if p is not None and p < 0.05:
                    sig_om += 1
                if p is not None:
                    cell_om = min(cell_om, p)
            if cell_oo < 0.05 / 9:
                sig_oo_bonf += 1
            if cell_om < 0.05 / 9:
                sig_om_bonf += 1
    verdict = "无可交易特异性" if sig_oo_bonf == 0 else "存在弱特异性（需进一步验证）"
    conclusion = {
        "n_cells": n_cells,
        "cells_significant_own_vs_other": sig_oo,
        "cells_significant_own_vs_market": sig_om,
        "cells_significant_own_vs_other_bonferroni": sig_oo_bonf,
        "cells_significant_own_vs_market_bonferroni": sig_om_bonf,
        "verdict": verdict,
        "note": "配对检验在行业级进行；9 个 cell = 3 变体 x 3 地平线；未做多重检验校正，"
                "Bonferroni 阈值为 0.05/9；任何显著 cell 需独立样本复验",
    }

    payload = {
        "meta": {
            "generated_at": pd.Timestamp.now().strftime("%Y-%m-%dT%H:%M:%S"),
            "nav_as_of": str(nav_all.index.max().date()),
            "n_industries": len(use_codes),
            "n_funds_in_pools": len(all_pool_codes),
            "n_market_funds": len(market_codes),
            "horizons": list(HORIZONS),
            "variants": list(factors.keys()),
            "random_baseline_p95_abs_ic": baseline_p95,
            "baseline_note": "基金级 H20 permutation 基线，非行业池口径，仅参考",
            "method_note": "IC 为 5 日采样 Spearman；无未来函数：因子 t 收盘确定，成交按 NAV(t+1)，"
                           "未来收益 fwd_h = nav(t+1+h)/nav(t+1) - 1",
        },
        "results": results,
        "by_year": by_year_out,
        "highlights": highlights,
        "conclusion": conclusion,
    }
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")

    print("\n=== 结论 ===")
    print(json.dumps(conclusion, ensure_ascii=False, indent=1))
    print("\n=== 配对检验汇总 ===")
    for fname in factors:
        for h in HORIZONS:
            c = results[fname][str(h)]
            oo = c["own_vs_other"]
            om = c["own_vs_market"]
            print("%-6s H%-2d own=%+.4f other=%+.4f (diff %+.4f, own>other %2.0f%%, wilcox p=%.3f) | "
                  "market=%+.4f (diff %+.4f, wilcox p=%.3f) | row top25 %2.0f%%" % (
                fname, h, oo["own_mean"], oo["other_mean"], oo["mean_diff"], oo["own_gt_pct"] * 100,
                oo["wilcoxon_p"] if oo["wilcoxon_p"] is not None else float("nan"),
                om["other_mean"], om["mean_diff"],
                om["wilcoxon_p"] if om["wilcoxon_p"] is not None else float("nan"),
                c["row_quantile"]["top25"]["pct"] * 100 if c["row_quantile"]["top25"]["pct"] is not None else float("nan")))
    print("\n已保存 -> %s (%.0fs)" % (OUT_PATH, time.time() - t0))


if __name__ == "__main__":
    main()
