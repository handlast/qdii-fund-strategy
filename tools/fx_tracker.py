#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
美元/人民币结汇跟踪
- 获取 USD/CNY 历史汇率
- 计算当前汇率在历史分位中的位置
- 计算汇率动量趋势
- 生成结汇建议：人民币强时多结，弱时少结

用法：
python fx_tracker.py
python fx_tracker.py --lookback 756 --budget 5000
"""

from __future__ import annotations

import argparse
import sys

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.config import RESULTS_DIR
from core.utils import (
    cached_df,
    scale_clip,
    rolling_percentile_low_is_good,
    weighted_score,
    amount_text,
    CACHE_TTL_HOURS,
)


try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def fetch_usdcny() -> pd.DataFrame:
    """获取 USD/CNY 历史汇率（多源降级）。"""
    def _from_akshare() -> pd.DataFrame:
        import akshare as ak
        for symbol in ("USDCNYC", "USDCNH"):
            try:
                raw = ak.forex_hist_em(symbol=symbol)
                if raw is not None and not raw.empty:
                    df = raw.rename(columns={"日期": "date", "最新价": "usdcny"}).copy()
                    df["date"] = pd.to_datetime(df["date"])
                    df["usdcny"] = pd.to_numeric(df["usdcny"], errors="coerce")
                    df = df[["date", "usdcny"]].dropna().drop_duplicates("date").sort_values("date")
                    if not df.empty:
                        return df.reset_index(drop=True)
            except Exception:
                continue
        return pd.DataFrame()

    df = cached_df("usdcny", _from_akshare, ttl_hours=CACHE_TTL_HOURS)
    if df is not None and not df.empty:
        df["date"] = pd.to_datetime(df["date"])
    return df


def analyze_fx(df: pd.DataFrame, lookback: int = 756) -> dict[str, float]:
    """分析汇率：分位、动量、趋势分。"""
    if df.empty or len(df) < 60:
        return {}

    usdcny = df["usdcny"]
    current = float(usdcny.iloc[-1])

    # 历史分位（低 = 人民币强 = 好时机）
    percentile_score = rolling_percentile_low_is_good(usdcny, min(lookback, len(usdcny)))
    current_percentile = float(percentile_score.iloc[-1]) if pd.notna(percentile_score.iloc[-1]) else 50.0

    # 动量（60 日/120 日）
    mom_60 = float(usdcny.pct_change(60).iloc[-1]) if len(usdcny) >= 60 else 0.0
    mom_120 = float(usdcny.pct_change(120).iloc[-1]) if len(usdcny) >= 120 else 0.0

    # 趋势分：动量为负（人民币走强）= 高分
    mom60_score = scale_clip(pd.Series([-mom_60]), -0.04, 0.04).iloc[0]
    mom120_score = scale_clip(pd.Series([-mom_120]), -0.06, 0.06).iloc[0]
    trend_score = mom60_score * 0.6 + mom120_score * 0.4

    # 综合结汇分：分位权重 60%，趋势权重 40%
    fx_score = current_percentile * 0.6 + trend_score * 0.4

    return {
        "current_rate": current,
        "percentile_score": current_percentile,
        "mom_60d": mom_60,
        "mom_120d": mom_120,
        "trend_score": trend_score,
        "fx_score": fx_score,
    }


def score_to_consolidate_amount(score: float, budget: float = 5000.0) -> float:
    """结汇分映射到建议结汇金额。分越高（人民币越强）建议结越多。"""
    ratio = max(0.0, min(1.0, score / 100.0))
    return float(np.floor(budget * ratio + 0.5))


def main() -> None:
    parser = argparse.ArgumentParser(description="美元/人民币结汇跟踪")
    parser.add_argument("--lookback", type=int, default=756, help="历史分位回看天数")
    parser.add_argument("--budget", type=float, default=5000.0, help="结汇预算（人民币）")
    args = parser.parse_args()

    print("获取 USD/CNY 汇率数据...")
    df = fetch_usdcny()
    if df is None or df.empty:
        print("获取汇率数据失败。")
        return

    print(f"   数据范围：{df['date'].min().date()} ~ {df['date'].max().date()}，{len(df)} 条")

    result = analyze_fx(df, args.lookback)
    if not result:
        print("数据分析失败。")
        return

    recommended = score_to_consolidate_amount(result["fx_score"], args.budget)

    print(f"\n{'='*70}")
    print(f"USD/CNY 结汇分析")
    print(f"{'='*70}")
    print(f"  当前汇率：{result['current_rate']:.4f}")
    print(f"  历史分位分：{result['percentile_score']:.1f}/100（越高=人民币越强=越该结）")
    print(f"  60 日变动：{result['mom_60d']:+.2%}")
    print(f"  120 日变动：{result['mom_120d']:+.2%}")
    print(f"  趋势分：{result['trend_score']:.1f}/100")
    print(f"  综合结汇分：{result['fx_score']:.1f}/100")
    print(f"  预算：{amount_text(args.budget)} 元")
    print(f"  建议结汇：{amount_text(recommended)} 元")

    if result["fx_score"] >= 70:
        print("\n  → 人民币处于强势区间，建议积极结汇。")
    elif result["fx_score"] >= 40:
        print("\n  → 汇率中性，可适量结汇或观望。")
    else:
        print("\n  → 人民币偏弱，建议暂缓结汇或少量结汇。")

    import csv
    RESULTS_DIR.mkdir(exist_ok=True)
    out_path = RESULTS_DIR / "fx_consolidation_advice.csv"
    with out_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=[
            "date", "current_rate", "percentile_score", "mom_60d", "mom_120d",
            "trend_score", "fx_score", "budget", "recommended_amount",
        ])
        writer.writeheader()
        writer.writerow({
            "date": pd.Timestamp.now().strftime("%Y-%m-%d"),
            "current_rate": f"{result['current_rate']:.4f}",
            "percentile_score": f"{result['percentile_score']:.1f}",
            "mom_60d": f"{result['mom_60d']:.4f}",
            "mom_120d": f"{result['mom_120d']:.4f}",
            "trend_score": f"{result['trend_score']:.1f}",
            "fx_score": f"{result['fx_score']:.1f}",
            "budget": f"{args.budget:.0f}",
            "recommended_amount": f"{recommended:.0f}",
        })
    print(f"\n建议已保存到：{out_path}")


if __name__ == "__main__":
    main()
