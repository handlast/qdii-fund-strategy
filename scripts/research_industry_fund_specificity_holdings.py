"""行业因子 -> 基金持仓穿透池 特异性检验 v1 (B 档)。

用 fund_portfolio_industry_allocation_em 拉取名称池基金的行业配置
（证监会大类，季度披露），以最新季度"农、林、牧、渔业"占净值比例
构建真农业暴露池，重跑 农业 L3 因子 vs 池未来收益 的时序 IC，
与纯名称池结果对比（名称池持仓不纯假设检验）。

用法: python scripts/research_industry_fund_specificity_holdings.py
输出: data/research/fund_industry_allocation.json
      results/research/industry_fund_specificity_holdings.json
"""
import argparse
import json
import sys
import time
from pathlib import Path

import akshare as ak
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts.research_industry_fund_specificity import (  # noqa: E402
    AGRI_KW,
    AUTO_KW,
    load_industry_factor,
    pool_by_keywords,
    time_series_ic,
)
from scripts.research_tfr_a_share_sector_policy import (  # noqa: E402
    NAV_DIR,
    equal_weight_forward_return,
    load_fund_names,
    load_nav_wide,
)

ALLOC_PATH = ROOT / "data" / "research" / "fund_industry_allocation.json"
OUT_PATH = ROOT / "results" / "research" / "industry_fund_specificity_holdings.json"
HORIZONS = (5, 10, 20)
AGRI_SECTOR_KW = ["农"]
AGRI_PCT_HIGH = 20.0   # 真农业池阈值（%）
AGRI_PCT_LOW = 5.0     # 低农业池阈值（%）


def fetch_allocation(code: str, years: list[str]) -> dict | None:
    """拉取基金行业配置，返回 {code, latest_date, agri_pct, rows}。"""
    for year in years:
        try:
            df = ak.fund_portfolio_industry_allocation_em(symbol=code, date=year)
        except Exception:
            continue
        if df is None or df.empty or "截止时间" not in df.columns:
            continue
        df["截止时间"] = pd.to_datetime(df["截止时间"], errors="coerce")
        df = df.dropna(subset=["截止时间"])
        if df.empty:
            continue
        latest = df["截止时间"].max()
        rows = df[df["截止时间"] == latest]
        agri = rows[rows["行业类别"].astype(str).str.contains("|".join(AGRI_SECTOR_KW), na=False)]
        agri_pct = float(agri["占净值比例"].sum()) if not agri.empty else 0.0
        return {
            "code": code,
            "latest_date": latest.date().isoformat(),
            "agri_pct": round(agri_pct, 2),
            "rows": rows[["行业类别", "占净值比例", "市值"]].round(2).to_dict("records"),
        }
    return None


def load_allocations(codes: list[str], cache: dict, years: list[str]) -> dict:
    out = {}
    for i, code in enumerate(codes, 1):
        if code in cache:
            out[code] = cache[code]
            continue
        rec = fetch_allocation(code, years)
        if rec:
            out[code] = rec
        time.sleep(0.15)
        if i % 10 == 0:
            print("  拉取进度 %d/%d" % (i, len(codes)))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--years", default="2026,2025")
    ap.add_argument("--out", default=None)
    ap.add_argument("--skip-fetch", action="store_true")
    args = ap.parse_args()
    out_path = Path(args.out) if args.out else OUT_PATH
    years = [y.strip() for y in args.years.split(",") if y.strip()]

    names = load_fund_names(ROOT / "data")
    agri_codes = pool_by_keywords(AGRI_KW, ["港股", "香港"])
    auto_codes = pool_by_keywords(AUTO_KW, [])
    print("名称池: 农业 %d | 汽车 %d" % (len(agri_codes), len(auto_codes)))

    cache: dict = {}
    if ALLOC_PATH.exists():
        cache = json.loads(ALLOC_PATH.read_text(encoding="utf-8"))
    recs = cache if args.skip_fetch else load_allocations(
        sorted(set(agri_codes + auto_codes)), cache, years)
    ALLOC_PATH.parent.mkdir(parents=True, exist_ok=True)
    ALLOC_PATH.write_text(json.dumps(recs, ensure_ascii=False, indent=1), encoding="utf-8")
    print("行业配置缓存: %d 只 (%s)" % (len(recs), ALLOC_PATH))

    got = {c: r for c, r in recs.items()}
    agri_hi = sorted(c for c in agri_codes if got.get(c, {}).get("agri_pct", 0) >= AGRI_PCT_HIGH)
    agri_lo = sorted(c for c in agri_codes if 0 <= got.get(c, {}).get("agri_pct", 0) < AGRI_PCT_LOW)
    auto_any = sorted(c for c in auto_codes if c in got)
    print("穿透池: 真农业(>=%.0f%%) %d | 低农业(<%.0f%%) %d | 汽车 %d" % (
        AGRI_PCT_HIGH, len(agri_hi), AGRI_PCT_LOW, len(agri_lo), len(auto_any)))
    for c in agri_hi:
        print("  真农业: %s %s agri=%.1f%% (%s)" % (
            c, names.get(c, ""), got[c]["agri_pct"], got[c]["latest_date"]))

    navs = {}
    pools = {"hold_agri": agri_hi, "hold_low": agri_lo}
    for pname, codes in pools.items():
        if codes:
            navs[pname] = load_nav_wide(NAV_DIR, codes)
    navs["name_agri"] = load_nav_wide(NAV_DIR, agri_codes)
    all_codes = sorted(p.stem.zfill(6) for p in NAV_DIR.glob("*.csv"))
    navs["market"] = load_nav_wide(NAV_DIR, all_codes)

    fwds = {pn: {h: equal_weight_forward_return(nv, h)[0] for h in HORIZONS}
            for pn, nv in navs.items()}
    factors = {
        "agri_bull": load_industry_factor(["种植业", "农业综合Ⅱ", "养殖业", "饲料", "农产品加工"], "bull_ratio_llm"),
        "agri_net": load_industry_factor(["种植业", "农业综合Ⅱ", "养殖业", "饲料", "农产品加工"], "net_signal"),
    }

    results = {}
    print("\n%-10s %-10s %3s %8s %8s %7s" % ("因子", "池", "H", "IC", "roll", "正率"))
    for fname, fac in factors.items():
        for pname, fw in fwds.items():
            for h in HORIZONS:
                ic = time_series_ic(fac, fw[h])
                if not ic:
                    continue
                results.setdefault(fname, {})[pname + "_" + str(h)] = ic
                print("%-10s %-10s %3d %8.4f %8.4f %6.0f%%" % (
                    fname, pname, h, ic["ic"], ic["roll_ic_mean"], ic["roll_pos_pct"] * 100))

    payload = {
        "pools": {pn: {"codes": codes, "names": {c: names.get(c, "") for c in codes}}
                  for pn, codes in pools.items()},
        "allocation": {c: {"agri_pct": r["agri_pct"], "latest_date": r["latest_date"]}
                       for c, r in got.items()},
        "results": results,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n已保存 -> %s" % out_path)


if __name__ == "__main__":
    main()