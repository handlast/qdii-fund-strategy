"""行业截面因子挖掘：L2 研报热力 + THS 行业行情 -> 因子 IC / 分层收益。

用法:
  python scripts/industry_factor_mine.py [--end 2026-08-07] [--min-industries 10]

因子族：
  行情动量: mom_5/10/20/60, mom_rev_1, vol_20/60, amount_ratio_5
  研报热度: rc_ma5, rc_surge_z, org_count, bull_ratio, kw_net,
            new_cov, deep, heat_30d, heat_7d_z
  组合:     heat_mom(heat_7d_z x mom_20), bull_mom(bull_ratio x mom_20)

验证：每交易日截面 Spearman IC（5 日采样去重叠），未来 5/10/20 日收益；
      IC 均值/ICIR/正IC率 + 五分位分层收益（Top-Bottom）。
输出: data/factor/industry_ic/industry_factor_ic.json
"""
import argparse
import json
import math
import os
import statistics
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
THS_DIR = ROOT / "data" / "raw" / "market" / "industry_ths"
HEAT_DIR = ROOT / "data" / "factor" / "daily" / "industry_heat"
MAP_PATH = ROOT / "data" / "reports" / "industry_ths_map.json"
OUT_PATH = ROOT / "data" / "factor" / "industry_ic" / "industry_factor_ic.json"

HORIZONS = (5, 10, 20)
COUNT_FIELDS = ("report_count", "org_count", "bull_count", "neutral_count",
                "new_coverage_count", "deep_count", "top_broker_count",
                "kw_bull_count", "kw_bear_count")


def load_returns() -> pd.DataFrame:
    """date x ths_code 收盘价矩阵。"""
    closes = {}
    for f in THS_DIR.glob("*.csv"):
        df = pd.read_csv(f)
        closes[f.stem] = df.set_index("date")["close"]
    panel = pd.DataFrame(closes).sort_index()
    return panel


def load_heat_by_name() -> pd.DataFrame:
    """按 (date, industry名) 聚合 L2 热力（同名多 code 合并）。"""
    rows = []
    for f in sorted(HEAT_DIR.glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        for s in d.get("sectors", []):
            rows.append(s)
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    g = df.groupby(["date", "industry"], dropna=False)
    out = g.agg(
        report_count=("report_count", "sum"),
        org_count=("org_count", "max"),
        bull_count=("bull_count", "sum"),
        neutral_count=("neutral_count", "sum"),
        new_coverage_count=("new_coverage_count", "sum"),
        deep_count=("deep_count", "sum"),
        top_broker_count=("top_broker_count", "sum"),
        kw_bull_count=("kw_bull_count", "sum"),
        kw_bear_count=("kw_bear_count", "sum"),
        heat_30d=("heat_30d", "max"),
        heat_7d=("heat_7d", "max"),
        heat_7d_z=("heat_7d_z", "max"),
    ).reset_index()
    rated = out["bull_count"] + out["neutral_count"]
    out["bull_ratio"] = np.where(rated > 0, out["bull_count"] / rated.replace(0, np.nan), np.nan)
    out["kw_net"] = out["kw_bull_count"] - out["kw_bear_count"]
    return out


def build_factor_panel(returns: pd.DataFrame, heat: pd.DataFrame):
    """返回 date x ths_code 因子面板（MultiIndex 长表 + 未来收益）。"""
    prices = returns
    dates = list(prices.index)
    dpos = {d: i for i, d in enumerate(dates)}
    n = len(dates)

    # 行情因子
    ret = prices.pct_change(fill_method=None)
    fac = {}
    for w in (5, 10, 20, 60):
        fac[f"mom_{w}"] = prices.pct_change(w, fill_method=None)
    fac["mom_rev_1"] = ret
    for w in (20, 60):
        fac[f"vol_{w}"] = ret.rolling(w).std()
    amt = {}
    for f in THS_DIR.glob("*.csv"):
        df = pd.read_csv(f)
        amt[f.stem] = df.set_index("date")["amount"]
    amt_panel = pd.DataFrame(amt).sort_index()
    fac["amount_ratio_5"] = amt_panel.rolling(5).mean() / amt_panel.rolling(60).mean()

    # 研报热力因子（按行业名映射到 ths code）
    code_of = {nm: v["ths_code"] for nm, v in json.loads(MAP_PATH.read_text(encoding="utf-8"))["mapping"].items()}
    heat = heat[heat["industry"].isin(code_of)].copy()
    heat["code"] = heat["industry"].map(code_of)
    heat = heat.dropna(subset=["code"]).drop_duplicates(["date", "code"], keep="first")
    heat = heat.set_index(["date", "code"])

    base = heat[["report_count", "org_count", "bull_ratio", "kw_net",
                 "new_coverage_count", "deep_count", "heat_30d", "heat_7d_z"]].copy()
    # report_count 平滑与激增 z
    rc = base["report_count"].unstack().sort_index()
    base["rc_ma5"] = rc.rolling(5, min_periods=3).mean().stack()
    med20 = rc.rolling(20, min_periods=10).median()
    mad20 = (rc - med20).abs().rolling(20, min_periods=10).median()
    base["rc_surge_z"] = ((rc - med20) / mad20.replace(0, np.nan)).stack()

    # 组合因子
    m20 = fac["mom_20"].stack().reset_index()
    m20.columns = ["date", "code", "mom_20"]
    base = base.reset_index().merge(m20, on=["date", "code"], how="left").set_index(["date", "code"])
    z = base["heat_7d_z"]
    br = base["bull_ratio"]
    base["heat_mom"] = z * base["mom_20"]
    base["bull_mom"] = br * base["mom_20"]

    # 未来收益
    fwd = {}
    for h in HORIZONS:
        fwd[h] = prices.shift(-h) / prices - 1
    long = base.reset_index()
    for name in ("mom_5", "mom_10", "mom_60", "mom_rev_1",
                 "vol_20", "vol_60", "amount_ratio_5"):
        tmp = fac[name].stack().reset_index()
        tmp.columns = ["date", "code", name]
        long = long.merge(tmp, on=["date", "code"], how="left")
    rows = []
    for _, row in long.iterrows():
        d, code = row["date"], row["code"]
        i = dpos.get(d)
        if i is None:
            continue
        r = {"date": d, "code": code}
        for k, v in row.items():
            if k in ("date", "code"):
                continue
            r[k] = None if pd.isna(v) else float(v)
        for h in HORIZONS:
            val = fwd[h].loc[d, code] if d in fwd[h].index and code in fwd[h].columns else np.nan
            r[f"fwd{h}"] = None if pd.isna(val) else float(val)
        rows.append(r)
    return pd.DataFrame(rows), dates


def spearman(x, y):
    mask = ~(pd.isna(x) | pd.isna(y))
    if mask.sum() < 8:
        return None
    xv, yv = x[mask], y[mask]
    rx = pd.Series(xv).rank().values
    ry = pd.Series(yv).rank().values
    if rx.std() == 0 or ry.std() == 0:
        return None
    return float(np.corrcoef(rx, ry)[0, 1])


def ic_series(long_df: pd.DataFrame, factor: str, horizon: int, dates: list):
    """按交易日截面 IC；5 日采样去重叠。"""
    out = []
    sub = long_df[["date", factor, f"fwd{horizon}"]].dropna(subset=[factor])
    grouped = sub.groupby("date")
    for k, g in grouped:
        ic = spearman(g[factor], g[f"fwd{horizon}"])
        if ic is not None:
            out.append((k, ic))
    out.sort()
    sampled = [ic for i, (_, ic) in enumerate(out) if i % 5 == 0]
    return out, sampled


def quantile_returns(long_df: pd.DataFrame, factor: str, horizon: int):
    """五分位组内未来收益均值（Top-Bottom）。"""
    sub = long_df[["date", factor, f"fwd{horizon}"]].dropna(subset=[factor, f"fwd{horizon}"])
    if sub.empty:
        return {}
    sub = sub.copy()
    sub["q"] = sub.groupby("date")[factor].transform(
        lambda s: pd.qcut(s.rank(method="first"), 5, labels=False, duplicates="drop"))
    sub = sub.dropna(subset=["q"])
    res = {}
    for q in range(5):
        vals = sub.loc[sub["q"] == q, f"fwd{horizon}"]
        res[f"q{q + 1}"] = float(vals.mean()) if len(vals) else None
    top = sub.loc[sub["q"] == 4, f"fwd{horizon}"]
    bot = sub.loc[sub["q"] == 0, f"fwd{horizon}"]
    res["top_bot"] = float(top.mean() - bot.mean()) if len(top) and len(bot) else None
    res["n"] = int(len(sub))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--end", default=None)
    ap.add_argument("--min-industries", type=int, default=10)
    args = ap.parse_args()
    returns = load_returns()
    heat = load_heat_by_name()
    print(f"行情: {returns.shape[0]} 天 x {returns.shape[1]} 行业 | 热力: {len(heat)} 行")
    long_df, dates = build_factor_panel(returns, heat)
    print(f"面板: {len(long_df)} 行")

    FACTORS = ["mom_5", "mom_10", "mom_20", "mom_60", "mom_rev_1",
               "vol_20", "vol_60", "amount_ratio_5",
               "rc_ma5", "rc_surge_z", "org_count", "bull_ratio", "kw_net",
               "new_coverage_count", "deep_count", "heat_30d", "heat_7d_z",
               "heat_mom", "bull_mom"]
    results = {}
    print(f"\n{'因子':<18} {'H':>3} {'IC':>7} {'ICIR':>6} {'正IC率':>6} {'Top-Bot':>9} {'n日':>6}")
    for fac in FACTORS:
        for h in HORIZONS:
            _, sampled = ic_series(long_df, fac, h, dates)
            if not sampled:
                continue
            mean_ic = statistics.mean(sampled)
            sd = statistics.stdev(sampled) if len(sampled) > 1 else 0
            icir = mean_ic / sd if sd > 0 else 0
            pos = sum(1 for v in sampled if v > 0) / len(sampled)
            qr = quantile_returns(long_df, fac, h)
            tb = qr.get("top_bot")
            results.setdefault(fac, {})[h] = {
                "ic": round(mean_ic, 4), "icir": round(icir, 3),
                "pos_pct": round(pos, 3), "top_bot": round(tb, 5) if tb is not None else None,
                "n_days": len(sampled),
            }
            tb_s = f"{tb:>9.4%}" if tb is not None else f"{'-':>9}"
            print(f"{fac:<18} {h:>3} {mean_ic:>7.4f} {icir:>6.2f} {pos:>6.1%} {tb_s}")
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps({"end": args.end or date.today().isoformat(),
                                    "factors": results}, ensure_ascii=False, indent=1),
                        encoding="utf-8")
    print(f"\n已保存 -> {OUT_PATH}")


if __name__ == "__main__":
    main()
