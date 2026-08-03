"""全量因子IC测试：NAV因子 + 雪球API因子。"""

import argparse
import logging
import sys
import time
from pathlib import Path

log = logging.getLogger(__name__)

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.ic_engine import compute_ic
from scripts._backtest_common import (
    DEFAULT_RETURN_BASIS,
    get_period_return,
    load_nav_frames_strict,
    select_return_nav_frame,
)

DATA_DIR = _ROOT / "data" / "historical"
NAV_DIR = DATA_DIR / "nav"

FACTOR_DIR = {
    "sharpe": 1, "sortino": 1, "calmar": 1, "max_drawdown": -1,
    "volatility": -1, "annualized_return": 1, "total_return": 1,
    "return_consistency": -1, "momentum_1m": 1, "momentum_3m": 1,
    "risk_reward": 1, "years": 1,
    "risk_reward_peer_1y": 1, "risk_resist_peer_1y": 1, "sharpe_xq_1y": 1,
    "risk_reward_peer_3y": 1, "rank_pct_1y": -1, "rank_pct_3m": -1,
    "profit_prob_1y": 1, "profit_prob_3y": 1,
}


def load_nav_data(
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> dict[str, pd.DataFrame]:
    data, rejected = load_nav_frames_strict(
        nav_dir=NAV_DIR,
        min_days=252,
        return_basis=return_basis,
    )
    if rejected:
        log.warning("nav_contract_rejected: %d NAV files excluded", len(rejected))
    return data


def build_segments() -> list[dict]:
    regimes = pd.read_csv(DATA_DIR / "regimes.csv", parse_dates=["date"])
    regimes["prev"] = regimes["regime"].shift(1)
    regimes["new_seg"] = regimes["regime"] != regimes["prev"]
    seg_ids = regimes["new_seg"].cumsum()
    segments = []
    for sid, grp in regimes.groupby(seg_ids):
        regime = grp["regime"].iloc[0]
        if regime == "unknown":
            continue
        start, end = grp["date"].iloc[0], grp["date"].iloc[-1]
        if max(1, (end - start).days / 30) < 2:
            continue
        segments.append({"regime": regime, "start": start, "end": end})
    return segments


def compute_nav_factors(
    nav_df: pd.DataFrame,
    as_of: pd.Timestamp,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> dict:
    frame = select_return_nav_frame(
        nav_df,
        return_basis=return_basis,
        context="full_factor_ic.compute_nav_factors",
    )
    sub = frame[frame["date"] <= as_of]
    if len(sub) < 60:
        return {}
    nav = sub["nav"].values
    n = len(nav)
    dr = np.diff(nav) / nav[:-1]
    years = n / 252
    ann_ret = (nav[-1] / nav[0]) ** (1 / years) - 1 if years > 0 else 0
    ann_vol = float(np.std(dr, ddof=1) * np.sqrt(252))
    sharpe = (ann_ret - 0.02) / ann_vol if ann_vol > 0 else 0
    cm = np.maximum.accumulate(nav)
    dd = (nav - cm) / cm
    max_dd = float(np.min(dd))
    calmar = ann_ret / abs(max_dd) if abs(max_dd) > 1e-8 else 0
    ds = dr[dr < 0]
    ds_std = float(np.std(ds, ddof=1) * np.sqrt(252)) if len(ds) > 10 else ann_vol
    sortino = (ann_ret - 0.02) / ds_std if ds_std > 0 else 0
    mom1 = float((nav[-1] / nav[-20] - 1)) if n >= 20 else 0
    mom3 = float((nav[-1] / nav[-60] - 1)) if n >= 60 else 0
    rr = ann_ret / abs(max_dd) if abs(max_dd) > 1e-8 else 0
    return {
        "sharpe": sharpe, "sortino": sortino, "calmar": calmar,
        "max_drawdown": max_dd, "volatility": ann_vol,
        "annualized_return": ann_ret, "total_return": nav[-1] / nav[0] - 1,
        "return_consistency": float(np.std(dr)),
        "momentum_1m": mom1, "momentum_3m": mom3,
        "risk_reward": rr, "years": years,
    }


def fetch_xq_factors(codes: list[str]) -> dict[str, dict]:
    """拉取雪球因子。"""
    import akshare as ak

    extra = {}
    for i, code in enumerate(codes):
        ef = {}

        try:
            df = ak.fund_individual_analysis_xq(symbol=code)
            if df is not None and not df.empty:
                for _, row in df.iterrows():
                    period = str(row["周期"]).strip()
                    if period == "近1年":
                        ef["risk_reward_peer_1y"] = float(row["较同类风险收益比"]) if pd.notna(row["较同类风险收益比"]) else 50
                        ef["risk_resist_peer_1y"] = float(row["较同类抗风险波动"]) if pd.notna(row["较同类抗风险波动"]) else 50
                        ef["sharpe_xq_1y"] = float(row["年化夏普比率"]) if pd.notna(row["年化夏普比率"]) else 0
                    elif period == "近3年":
                        ef["risk_reward_peer_3y"] = float(row["较同类风险收益比"]) if pd.notna(row["较同类风险收益比"]) else 50
        except Exception as e:
            log.debug("基金评价数据获取失败 %s: %s", code, e)

        try:
            df = ak.fund_individual_achievement_xq(symbol=code)
            if df is not None and not df.empty:
                stage = df[df["业绩类型"] == "阶段业绩"]
                for _, row in stage.iterrows():
                    period = str(row["周期"]).strip()
                    rank_str = str(row["周期收益同类排名"])
                    if "/" in rank_str:
                        parts = rank_str.split("/")
                        rank_pct = float(parts[0]) / float(parts[1]) * 100
                    else:
                        rank_pct = 50
                    if period == "近1年":
                        ef["rank_pct_1y"] = rank_pct
                    elif period == "近3月":
                        ef["rank_pct_3m"] = rank_pct
        except Exception as e:
            log.debug("基金排名数据获取失败 %s: %s", code, e)

        try:
            df = ak.fund_individual_profit_probability_xq(symbol=code)
            if df is not None and not df.empty:
                for _, row in df.iterrows():
                    hold = str(row["持有时长"]).strip()
                    if hold == "满1年":
                        ef["profit_prob_1y"] = float(row["盈利概率"]) if pd.notna(row["盈利概率"]) else 50
                    elif hold == "满3年":
                        ef["profit_prob_3y"] = float(row["盈利概率"]) if pd.notna(row["盈利概率"]) else 50
        except Exception as e:
            log.debug("盈利概率数据获取失败: %s", e)

        if ef:
            extra[code] = ef

        if (i + 1) % 20 == 0:
            print(f"  {i+1}/{len(codes)} ({len(extra)} 有数据)")
        time.sleep(0.2)

    return extra


def main() -> None:
    argparse.ArgumentParser(description="全量因子 IC 测试").parse_args()
    print("加载数据...")
    nav_data = load_nav_data(return_basis=DEFAULT_RETURN_BASIS)
    segments = build_segments()
    codes = list(nav_data.keys())
    print(f"  基金: {len(codes)}, 段: {len(segments)}")

    # 拉雪球因子
    cache_file = DATA_DIR / "xq_factors.csv"
    if cache_file.exists():
        print("从缓存加载雪球因子...")
        xq_df = pd.read_csv(cache_file)
        extra_factors = {}
        for _, row in xq_df.iterrows():
            code = str(row["code"]).zfill(6)
            ef = {k: row[k] for k in xq_df.columns if k != "code" and pd.notna(row[k])}
            if ef:
                extra_factors[code] = ef
        print(f"  缓存: {len(extra_factors)} 只")
    else:
        print("拉取雪球因子...")
        extra_factors = fetch_xq_factors(codes)
        # 保存缓存
        rows = []
        for code, ef in extra_factors.items():
            row = {"code": code}
            row.update(ef)
            rows.append(row)
        pd.DataFrame(rows).to_csv(cache_file, index=False)
        print(f"  保存: {len(extra_factors)} 只")

    # 预计算
    print("\n预计算...")
    precomputed = []
    for si, seg in enumerate(segments):
        raw = {}
        fwd = {}
        for code, df in nav_data.items():
            f = compute_nav_factors(
                df,
                seg["start"],
                return_basis=DEFAULT_RETURN_BASIS,
            )
            if not f:
                continue
            if code in extra_factors:
                f.update(extra_factors[code])
            ret = get_period_return(
                df,
                pd.Timestamp(seg["start"]) + pd.Timedelta(days=1),
                pd.Timestamp(seg["end"]),
                return_basis=DEFAULT_RETURN_BASIS,
            )
            if ret is None:
                continue
            raw[code] = f
            fwd[code] = ret
        if len(raw) < 10:
            continue
        precomputed.append({"regime": seg["regime"], "raw": raw, "fwd": fwd, "n": len(raw)})

    # 全量因子IC
    all_factors = set()
    for pc in precomputed:
        for code, fdict in pc["raw"].items():
            all_factors.update(fdict.keys())

    print(f"\n{'='*80}")
    print(f"全量因子IC测试 ({len(all_factors)} 个因子)")
    print(f"{'='*80}")
    print(f"{'因子':<25s} {'IC':>7s} {'稳定':>5s} {'牛IC':>7s} {'中IC':>7s} {'熊IC':>7s} {'段':>3s}")

    results = []
    for fname in sorted(all_factors):
        direction = FACTOR_DIR.get(fname, 1)
        all_ics = []
        ics_by_r = {"bull": [], "neutral": [], "bear": []}
        for pc in precomputed:
            codes_common = [c for c in pc["raw"] if fname in pc["raw"][c] and c in pc["fwd"]]
            if len(codes_common) < 10:
                continue
            vals = [direction * pc["raw"][c].get(fname, 0) for c in codes_common]
            rets = [pc["fwd"][c] for c in codes_common]
            ic = compute_ic(vals, rets)
            if not np.isfinite(ic):
                continue
            all_ics.append(ic)
            ics_by_r[pc["regime"]].append(ic)
        if len(all_ics) < 5:
            continue
        avg = float(np.mean(all_ics))
        stab = sum(1 for x in all_ics if x > 0) / len(all_ics)
        bull = float(np.mean(ics_by_r["bull"])) if ics_by_r["bull"] else 0
        neut = float(np.mean(ics_by_r["neutral"])) if ics_by_r["neutral"] else 0
        bear = float(np.mean(ics_by_r["bear"])) if ics_by_r["bear"] else 0
        tag = "***" if avg > 0.03 and stab > 0.6 else ("**" if avg > 0.02 else ("*" if avg > 0.01 else ""))
        useful = "✓" if avg > 0.03 and stab > 0.5 else ("?" if avg > 0.01 else "✗")
        results.append((fname, avg, stab, bull, neut, bear, len(all_ics), useful))
        print(f"{fname:<25s} {avg:>7.4f} {stab:>4.0%} {bull:>7.4f} {neut:>7.4f} {bear:>7.4f} {len(all_ics):>3d} {useful} {tag}")

    # 排名
    results.sort(key=lambda x: x[1], reverse=True)
    print(f"\n{'='*80}")
    print(f"全量因子排名")
    print(f"{'='*80}")
    for i, (fname, avg, stab, bull, neut, bear, nseg, useful) in enumerate(results, 1):
        src = "雪球" if fname in extra_factors.get(list(extra_factors.keys())[0], {}) else "NAV"
        print(f"{i:2d}. {fname:<25s} IC={avg:.4f} 稳定={stab:.0%} [{src}] -> {useful}")


if __name__ == "__main__":
    main()
