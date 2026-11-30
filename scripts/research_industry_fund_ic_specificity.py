"""全行业因子 -> 基金池 特异性检验 v1（研究级，严格 T+1 对齐）。

问题：行业因子是否"自动识别"对应行业基金？
- 对每个有池行业 i：因子(factor_i) 对 本行业基金池未来收益 的时序 IC，
  对照：同一因子对其他行业基金池、全市场基金池 的 IC。
- 无未来函数：因子 r 收盘后确定；成交按 NAV(r+1)，未来收益从 NAV(r+1) 起算：
  fwd_h(t) = nav(t+1+h)/nav(t+1) - 1（与 ETF 版回测口径一致）。
输出: results/research/industry_fund_ic_specificity.json
"""
import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.factor_scope import ROUTING_VERSION, resolve_industry_scope  # noqa: E402
from scripts.industry_factor_check import market_factors  # noqa: E402
from scripts.industry_factor_llm_check import llm_factors_wide  # noqa: E402
from scripts.industry_factor_mine import load_returns  # noqa: E402
from scripts.research_industry_fund_specificity import time_series_ic  # noqa: E402
from scripts.research_industry_rotation_etf import load_nav_wide_acc  # noqa: E402
from scripts.research_tfr_a_share_sector_policy import (  # noqa: E402
    EXCLUDED_FUND_KEYWORDS,
    NAV_DIR,
    count_csv_rows,
    load_fund_names,
)

POOL_PATH = ROOT / "data" / "research" / "industry_fund_pool.json"
OUT_PATH = ROOT / "results" / "research" / "industry_fund_ic_specificity.json"
HORIZONS = (5, 10, 20)
MIN_FACTOR_DAYS = 40

GLOBAL_EXCLUDE = tuple(k for k in EXCLUDED_FUND_KEYWORDS if k != "黄金")


import warnings
warnings.filterwarnings("ignore", category=RuntimeWarning)
warnings.filterwarnings("ignore", category=UserWarning)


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


def rc(*frames):
    """组合因子：各输入先做滚动分位，再等权平均（修复全样本 rank 泄漏）。"""
    out = None
    for fr in frames:
        r = pct_roll(fr)
        out = r if out is None else out.add(r, fill_value=0)
    return out / len(frames)


def ts_ic(factor: pd.Series, fwd: pd.Series) -> float:
    """5 日采样时序 Spearman IC（快版，无滚动）。"""
    df = pd.concat([factor.rename("f"), fwd.rename("r")], axis=1).dropna()
    if len(df) < 40:
        return float("nan")
    sampled = df.iloc[::5]
    return float(sampled["f"].corr(sampled["r"], method="spearman"))


def need_funds(pool_size: int) -> int:
    if pool_size <= 1:
        return 1
    return min(pool_size, max(2, math.ceil(pool_size * 0.5)))


def strict_pool_forward(nav: pd.DataFrame, horizon: int) -> pd.Series:
    """严格 T+1：信号 t 收盘 -> NAV(t+1) 成交 -> 未来 h 日收益。"""
    panel = nav.shift(-(horizon + 1)) / nav.shift(-1) - 1.0
    counts = panel.count(axis=1)
    fwd = panel.mean(axis=1, skipna=True)
    fwd[counts < need_funds(nav.shape[1])] = np.nan
    return fwd.sort_index()


def main():
    parser = argparse.ArgumentParser(description="全行业因子到相关基金池的特异性 IC 审计")
    parser.add_argument("--out", default=None)
    args = parser.parse_args()
    out_path = Path(args.out) if args.out else OUT_PATH

    ths = json.loads((ROOT / "data" / "reports" / "ths_industry_list.json").read_text(encoding="utf-8"))["industries"]
    pools = json.loads(POOL_PATH.read_text(encoding="utf-8"))
    names = load_fund_names(ROOT / "data")

    scope_by_code = {
        str(code): resolve_industry_scope((str(code),), pools)
        for code in pools
    }

    # 因子面板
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

    # 池（有池行业 + 全市场）
    pool_of = {
        code: list(scope.fund_codes)
        for code, scope in scope_by_code.items()
        if scope.status == "resolved" and scope.fund_codes
    }
    all_pool_codes = sorted({c for cs in pool_of.values() for c in cs})
    market_codes = sorted(
        c for c, r in count_csv_rows(p) for p in []  # placeholder
    ) if False else None
    # 全市场池：净值库中非全局排除、行数>=250
    rows_by_code = {p.stem.zfill(6): count_csv_rows(p) for p in NAV_DIR.glob("*.csv")}
    market_codes = sorted(c for c, n in rows_by_code.items()
                          if n >= 250 and (not names.get(c) or
                          not any(k in names[c] for k in GLOBAL_EXCLUDE)))
    print("有池行业: %d | 池基金去重: %d | 全市场基金: %d" % (
        len(pool_of), len(all_pool_codes), len(market_codes)))

    # 净值（acc_nav，一次加载）
    nav_all = load_nav_wide_acc(NAV_DIR, sorted(set(all_pool_codes + market_codes)))
    print("净值面板: %s x %d 基金" % (nav_all.index.min().date(), nav_all.shape[1]))

    # 各池严格未来收益
    fwd_of = {}
    for c, codes in pool_of.items():
        fwd_of[c] = {h: strict_pool_forward(nav_all[list(codes)].dropna(axis=1, how="all"), h)
                     for h in HORIZONS}
    fwd_market = {h: strict_pool_forward(nav_all[market_codes], h) for h in HORIZONS}

    # 因子覆盖行业（有池 + 因子天数 >= 40）
    use_codes = [c for c in pool_of if c in bull and bull[c].dropna().shape[0] >= MIN_FACTOR_DAYS]
    use_codes.sort()
    print("IC 检验行业: %d" % len(use_codes))

    # 对角 + 全市场对照
    diag = {}
    for fname, fac in factors.items():
        diag[fname] = {}
        for c in use_codes:
            row = {"scope": scope_by_code[c].to_dict()}
            for h in HORIZONS:
                ic = time_series_ic(fac[c], fwd_of[c][h])
                if ic:
                    row["own_%d" % h] = ic
                icm = time_series_ic(fac[c], fwd_market[h])
                if icm:
                    row["market_%d" % h] = icm
            diag[fname][c] = row

    # 交叉矩阵（H10，快版 IC）
    cross = {}
    for fname, fac in factors.items():
        cross[fname] = {}
        for i in use_codes:
            cross[fname][i] = {j: round(ts_ic(fac[i], fwd_of[j][10]), 4)
                               for j in use_codes}
    cross10 = {f: {i: {j: v for j, v in row.items() if not math.isnan(v)}
                   for i, row in rows.items()} for f, rows in cross.items()}

    # 汇总：own vs other vs market（H10）
    summary = {}
    for fname in factors:
        own, other, market = [], [], []
        own_gt_mkt, own_gt_other = [], []
        for i in use_codes:
            o = diag[fname][i].get("own_10", {}).get("ic")
            m = diag[fname][i].get("market_10", {}).get("ic")
            if o is not None:
                own.append(o)
            if m is not None:
                market.append(m)
            if o is not None and m is not None:
                own_gt_mkt.append(1 if o > m else 0)
            for j in use_codes:
                if j == i:
                    continue
                v = cross10[fname][i].get(j)
                if v is not None and not math.isnan(v):
                    other.append(v)
            if o is not None:
                ov = [cross10[fname][i].get(j) for j in use_codes if j != i]
                ov = [x for x in ov if x is not None and not math.isnan(x)]
                if ov:
                    own_gt_other.append(1 if o > float(np.mean(ov)) else 0)
        own_a = np.array(own); other_a = np.array(other); market_a = np.array(market)
        summary[fname] = {
            "n_industry": len(use_codes),
            "own_mean": round(float(own_a.mean()), 4) if len(own_a) else None,
            "own_pos_pct": round(float((own_a > 0).mean()), 3) if len(own_a) else None,
            "other_mean": round(float(other_a.mean()), 4) if len(other_a) else None,
            "other_pos_pct": round(float((other_a > 0).mean()), 3) if len(other_a) else None,
            "market_mean": round(float(market_a.mean()), 4) if len(market_a) else None,
            "own_gt_other_mean_pct": round(float(np.mean(own_gt_other)), 3) if own_gt_other else None,
            "own_gt_market_pct": round(float(np.mean(own_gt_mkt)), 3) if own_gt_mkt else None,
        }

    # 展示：农业因子 vs 农业/汽车/电池/半导体/全市场 池
    showcase = {}
    for i in ["881101", "881125", "881281", "881121"]:
        if i not in use_codes:
            continue
        showcase[i] = {"name": ths.get(i, i)}
        for fname, fac in factors.items():
            showcase[i][fname] = {
                "agri_pool": round(ts_ic(fac[i], fwd_of["881101"][10]), 4) if "881101" in fwd_of else None,
                "auto_pool": round(ts_ic(fac[i], fwd_of["881125"][10]), 4) if "881125" in fwd_of else None,
                "battery_pool": round(ts_ic(fac[i], fwd_of["881281"][10]), 4) if "881281" in fwd_of else None,
                "semi_pool": round(ts_ic(fac[i], fwd_of["881121"][10]), 4) if "881121" in fwd_of else None,
                "market_pool": round(ts_ic(fac[i], fwd_market[10]), 4),
            }

    payload = {
        "meta": {
            "horizons": list(HORIZONS),
            "min_factor_days": MIN_FACTOR_DAYS,
            "pool_path": str(POOL_PATH),
            "n_industries_with_pool": len(pool_of),
            "n_funds_in_pools": len(all_pool_codes),
            "n_market_funds": len(market_codes),
            "ic_industries": use_codes,
            "routing_version": ROUTING_VERSION,
            "primary_scope": "industry_code_to_related_industry_fund_pool",
            "control_scope": "market_pool_is_control_only_not_primary",
            "scope_status_counts": {
                status: sum(scope.status == status for scope in scope_by_code.values())
                for status in ("resolved", "partial", "unknown")
            },
        },
        "diag": diag,
        "cross_h10": cross10,
        "summary": summary,
        "showcase": showcase,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")

    print("\n=== 特异性汇总（H10）===")
    for fname, s in summary.items():
        print("%-6s own=%+.4f pos=%3.0f%% | other=%+.4f pos=%3.0f%% | market=%+.4f | own>other均值 %3.0f%% | own>market %3.0f%%" % (
            fname, s["own_mean"], s["own_pos_pct"] * 100, s["other_mean"], s["other_pos_pct"] * 100,
            s["market_mean"], s["own_gt_other_mean_pct"] * 100, s["own_gt_market_pct"] * 100))
    print("\n=== 展示（H10 因子 vs 各池）===")
    for i, v in showcase.items():
        print("因子来源 %s %s:" % (i, v["name"]))
        for fname in factors:
            r = v[fname]
            print("  %-6s 农业池=%+.4f 汽车池=%+.4f 电池池=%+.4f 半导体池=%+.4f 全市场=%+.4f" % (
                fname, r["agri_pool"] or float("nan"), r["auto_pool"] or float("nan"),
                r["battery_pool"] or float("nan"), r["semi_pool"] or float("nan"), r["market_pool"]))
    print("\n已保存 -> %s" % out_path)


if __name__ == "__main__":
    main()
