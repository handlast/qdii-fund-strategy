"""反转因子修复：滚动 IC 定位失效 + 变体对比 + 市场环境条件化。

用法: python scripts/industry_factor_fix.py
输出: data/factor/industry_ic/industry_factor_fix.json
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts.industry_factor_check import daily_ic, market_factors  # noqa: E402
from scripts.industry_factor_mine import load_returns  # noqa: E402

OUT_PATH = ROOT / "data" / "factor" / "industry_ic" / "industry_factor_fix.json"


def load_index_close(name="sh000300"):
    p = ROOT / "data" / "raw" / "market" / "index" / f"{name}.csv"
    df = pd.read_csv(p)
    return df.set_index("date")["close"]


def rolling_ic(ic: pd.Series, window=60, step=10):
    """60 交易日滚动窗口 IC 均值（10 日步长）。"""
    out = {}
    idx = list(ic.index)
    for i in range(0, len(idx) - window + 1, step):
        w = ic.iloc[i:i + window]
        out[idx[i + window - 1]] = round(float(w.mean()), 4)
    return pd.Series(out)


def main():
    prices = load_returns()
    mf = market_factors(prices)
    idx_close = load_index_close()
    fwd20 = prices.shift(-20) / prices - 1

    rev60 = -mf["mom_60"]
    rev_amt = -mf["amount_ratio_5"]
    rev60_vol = -mf["mom_60"] / mf["vol_60"].replace(0, np.nan)
    rev60_skip5 = -(mf["mom_60"] - mf["mom_5"])
    rev_mix = (rev60.rank(axis=1, pct=True) + rev_amt.rank(axis=1, pct=True)) / 2

    print("== 滚动 IC（60日窗口，20日 horizon，IC 序列 10 日步长）==")
    for name, fac in [("rev60", rev60), ("rev_amt", rev_amt),
                      ("rev60_vol", rev60_vol), ("rev60_skip5", rev60_skip5),
                      ("rev_mix", rev_mix)]:
        ic = daily_ic(fac, fwd20)
        r = rolling_ic(ic)
        # 找由正转负的时点
        flip = None
        prev = None
        for d, v in r.items():
            if prev is not None and prev > 0 and v < 0:
                flip = (d, prev, v)
                break
            prev = v
        tail = r.iloc[-4:]
        print(f"{name:<12} 最近滚动IC: " + ", ".join(f"{d}={v:.3f}" for d, v in tail.items())
              + (f" | 首翻负: {flip[0]} ({flip[1]:.3f}->{flip[2]:.3f})" if flip else " | 未翻负"))

    print("\n== 分年度 IC（20日 horizon）==")
    summary = {}
    for name, fac in [("rev60", rev60), ("rev_amt", rev_amt),
                      ("rev60_vol", rev60_vol), ("rev60_skip5", rev60_skip5),
                      ("rev_mix", rev_mix)]:
        ic = daily_ic(fac, fwd20)
        sampled = ic.iloc[::5]
        years = {}
        for y, g in sampled.groupby(sampled.index.str[:4]):
            years[y] = round(float(g.mean()), 4)
        summary[name] = years
        print(f"{name:<12} " + " ".join(f"{y}: {v:+.4f}" for y, v in years.items()))

    print("\n== 市场环境条件化（sh000300 60日趋势，20日 horizon）==")
    trend = idx_close.pct_change(60).rename("trend")
    regime = pd.DataFrame({"trend": trend})
    cond = {}
    for name, fac in [("rev60", rev60), ("rev_amt", rev_amt), ("rev_mix", rev_mix)]:
        ic = daily_ic(fac, fwd20)
        joined = pd.concat([ic.rename("ic"), regime["trend"].reindex(ic.index)], axis=1).dropna()
        up = joined.loc[joined["trend"] > 0, "ic"]
        dn = joined.loc[joined["trend"] <= 0, "ic"]
        cond[name] = {"up_n": int(len(up)), "up_ic": round(float(up.mean()), 4) if len(up) else None,
                      "down_n": int(len(dn)), "down_ic": round(float(dn.mean()), 4) if len(dn) else None}
        print(f"{name:<12} 上涨期 n={cond[name]['up_n']} IC={cond[name]['up_ic']} | "
              f"下跌期 n={cond[name]['down_n']} IC={cond[name]['down_ic']}")

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps({"by_year": summary, "regime": cond},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n已保存 -> {OUT_PATH}")


if __name__ == "__main__":
    main()
