"""行业 L3 语义因子 轮动回测 v2（行业 ETF 可投资版本）。

THS 行业 -> 行业 ETF 名称映射（手工表），拉取 ETF 净值后，
双周调仓按因子截面 TopK 行业等权持有对应 ETF；
基准 = 映射 ETF 等权。评估与指数级结果对比。

用法: python scripts/research_industry_rotation_etf.py
输出: results/research/industry_rotation_etf.json
      results/research/industry_rotation_etf_curve.csv
      data/research/industry_etf_map.json
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from core.data_fetcher import fetch_fund_nav_from_akshare  # noqa: E402
from scripts.industry_factor_llm_check import llm_factors_wide  # noqa: E402
from scripts.research_industry_rotation import (  # noqa: E402
    daily_returns,
    rebalance_dates,
    stats,
)
from scripts.research_tfr_a_share_sector_policy import NAV_DIR  # noqa: E402


def load_nav_wide_acc(nav_dir: Path, codes: list[str]) -> pd.DataFrame:
    """按累计净值(acc_nav，含分红再投)加载宽表；acc_nav 缺失回退 nav。"""
    frames = {}
    for code in codes:
        path = nav_dir / f"{code}.csv"
        if not path.exists():
            continue
        try:
            df = pd.read_csv(path)
        except Exception:
            continue
        if "date" not in df.columns:
            continue
        col = "acc_nav" if "acc_nav" in df.columns else "nav"
        df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.normalize()
        df[col] = pd.to_numeric(df[col], errors="coerce")
        df = df.dropna(subset=["date", col]).sort_values("date").drop_duplicates("date", keep="last")
        if len(df) < 250:
            continue
        frames[code] = df.set_index("date")[col].astype(float)
    if not frames:
        return pd.DataFrame()
    return pd.DataFrame(frames).sort_index().replace([float("inf"), float("-inf")], float("nan"))

OUT_JSON = ROOT / "results" / "research" / "industry_rotation_etf.json"
OUT_CSV = ROOT / "results" / "research" / "industry_rotation_etf_curve.csv"
MAP_PATH = ROOT / "data" / "research" / "industry_etf_map.json"
FACTOR_COLS = ("bull_ratio_llm", "net_signal")
TOPK_LIST = (5, 10)
EXCLUDE = ("联接", "科创", "创业", "双创", "中证500", "沪深300", "中银",
           "港股", "海外", "全球", "标普", "纳斯达克", "日经", "德国", "法国")

# THS 行业 -> ETF 名称关键词（优先主行业 ETF；每行业最终只选 1 只）
ETF_KW = {
    "881157": "证券ETF", "881155": "银行ETF", "881166": "军工ETF",
    "881121": "半导体ETF", "881140": "医药ETF", "881141": "中药ETF",
    "881133": "酒ETF", "881134": "食品饮料ETF", "881281": "电池ETF",
    "881279": "光伏ETF", "881125": "汽车ETF", "881101": "农业ETF",
    "881102": "养殖ETF", "881103": "粮食ETF", "881105": "煤炭ETF",
    "881112": "钢铁ETF", "881168": "有色ETF", "881153": "房地产ETF",
    "881115": "建材ETF", "881173": "家电ETF", "881130": "计算机ETF",
    "881129": "通信ETF", "881164": "传媒ETF", "881275": "游戏ETF",
    "881108": "化工ETF", "881109": "化工ETF", "881284": "环保ETF",
    "881145": "电力ETF", "881107": "石油ETF", "881270": "电子ETF",
    "881160": "旅游ETF", "881118": "机械ETF", "881151": "航空ETF",
}


def pick_etf(etf_df: pd.DataFrame, kw: str) -> tuple[str, str] | None:
    hit = etf_df[etf_df["名称"].astype(str).str.contains(kw, na=False)]
    hit = hit[~hit["名称"].astype(str).str.contains("|".join(EXCLUDE), na=False)]
    if hit.empty:
        return None
    hit = hit.sort_values("总市值", ascending=False)
    return str(hit.iloc[0]["代码"]).zfill(6), str(hit.iloc[0]["名称"])


def ensure_nav(code: str) -> bool:
    path = NAV_DIR / f"{code}.csv"
    if path.exists():
        try:
            df = pd.read_csv(path, usecols=["date"])
            if df["date"].min() <= "2022-12-31":
                return True
        except Exception:
            pass
    try:
        df = fetch_fund_nav_from_akshare(code)
        df.to_csv(path, index=False)
        return True
    except Exception as exc:
        print("  NAV FAIL %s: %s" % (code, type(exc).__name__))
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--freq", default="2W", choices=["M", "2W"])
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    pkl = ROOT / "tmp" / "etf_spot.pkl"
    if pkl.exists():
        etf = pd.read_pickle(pkl)
    else:
        import akshare as ak
        etf = ak.fund_etf_spot_em()
    print("ETF 列表: %d 只" % len(etf))

    mapping = {}
    for code, kw in sorted(ETF_KW.items()):
        if code in mapping:
            continue
        picked = pick_etf(etf, kw)
        if picked:
            mapping[code] = {"code": picked[0], "name": picked[1], "kw": kw}
    MAP_PATH.parent.mkdir(parents=True, exist_ok=True)
    MAP_PATH.write_text(json.dumps(mapping, ensure_ascii=False, indent=1), encoding="utf-8")
    print("行业映射: %d 个行业 -> ETF" % len(mapping))
    for code, rec in sorted(mapping.items()):
        print("  %s %-18s -> %s %s" % (code, rec["kw"], rec["code"], rec["name"]))

    print("补拉 ETF 净值 ...")
    for code, rec in sorted(mapping.items()):
        if ensure_nav(rec["code"]):
            rec["nav_ok"] = True
        else:
            rec["nav_ok"] = False
    MAP_PATH.write_text(json.dumps(mapping, ensure_ascii=False, indent=1), encoding="utf-8")

    codes_ok = [rec["code"] for rec in mapping.values() if rec.get("nav_ok")]
    print("净值可用 ETF: %d / %d" % (len(codes_ok), len(mapping)))
    nav_wide = load_nav_wide_acc(NAV_DIR, codes_ok)
    ret = nav_wide.pct_change(fill_method=None)
    print("ETF 净值面板: %d 天 x %d 只 (%s .. %s)" % (
        ret.shape[0], ret.shape[1], ret.index.min().date(), ret.index.max().date()))
    ret = ret[ret.index >= "2023-01-01"]

    etf_of_ths = {code: rec["code"] for code, rec in mapping.items() if rec.get("nav_ok")}
    panels = llm_factors_wide(fill_zero=False)
    bench = ret.mean(axis=1, skipna=True)

    results, curves = {}, {}
    print("\n%-16s %4s %8s %8s %7s %8s %8s %6s" % (
        "因子", "K", "年化", "基准年化", "Sharpe", "超额", "最大回撤", "胜率"))
    for col in FACTOR_COLS:
        fac = panels[col].copy()
        fac.index = pd.to_datetime(fac.index)
        # 行业因子 -> 行业 ETF 收益矩阵（无 ETF 的行业剔除）
        use_codes = [c for c in fac.columns if c in etf_of_ths]
        fac = fac[use_codes]
        ret_use = ret[[etf_of_ths[c] for c in use_codes]]
        ret_use.columns = use_codes
        for k in TOPK_LIST:
            port, rb = rotation_nav_etf(fac, ret_use, k, args.freq)
            st = stats(port, bench)
            results[f"{col}_top{k}"] = {"freq": args.freq, "k": k, "n_etf": len(use_codes), **st,
                                        "rebalance_dates": [d.date().isoformat() for d in rb]}
            curves[f"{col}_top{k}"] = pd.concat([port.rename("port"), bench.rename("bench")], axis=1)
            print("%-16s %4d %8.4f %8.4f %7.3f %8.4f %8.4f %6.0f%%" % (
                col, k, st.get("port", {}).get("ann", float("nan")),
                st.get("bench", {}).get("ann", float("nan")),
                st.get("port", {}).get("sharpe", float("nan")),
                st.get("excess_ann", float("nan")),
                st.get("port", {}).get("max_dd", float("nan")),
                st.get("win_rate", float("nan")) * 100))

    out = Path(args.out) if args.out else OUT_JSON
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    curve = pd.concat(curves, axis=1)
    curve.to_csv(OUT_CSV)
    print("\n已保存 -> %s, %s" % (out, OUT_CSV))


def rotation_nav_etf(fac: pd.DataFrame, ret: pd.DataFrame, k: int, freq: str):
    """同指数版，但收益来自行业对应 ETF（列名=行业 code）。"""
    dates = fac.index.intersection(ret.index)
    fac = fac.loc[dates]
    ret = ret.loc[dates]
    rb = rebalance_dates(dates, freq)
    selected: list[str] = []
    port_ret = pd.Series(np.nan, index=dates)
    for d in dates:
        if d in rb:
            row = fac.loc[d].dropna()
            if len(row) >= k:
                selected = list(row.nlargest(k).index)
            else:
                selected = list(row.index)
        if selected:
            port_ret.loc[d] = ret.loc[d, selected].mean(skipna=True)
    return port_ret, rb


if __name__ == "__main__":
    main()