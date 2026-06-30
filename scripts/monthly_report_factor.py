"""月度研报因子回溯：按月切片原始研报→逐月重算stock signal→逐月重算fund factor。

前提：先跑 fund_report_factor.py 拉取原始研报到 data/reports/raw/*.csv

用法：
    python scripts/monthly_report_factor.py
    python scripts/monthly_report_factor.py --start 2022-01
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

DATA_DIR = _ROOT / "data" / "historical"
REPORT_DIR = _ROOT / "data" / "reports"
RAW_DIR = REPORT_DIR / "raw"
HOLDING_CACHE = REPORT_DIR / "fund_holdings.csv"
OUTPUT = DATA_DIR / "fund_report_factors_monthly.csv"


def load_raw_reports() -> dict[str, pd.DataFrame]:
    """加载所有原始研报，按stock_code分组。"""
    reports = {}
    for f in RAW_DIR.glob("*.csv"):
        code = f.stem
        df = pd.read_csv(f)
        if "pub_date" not in df.columns or df.empty:
            continue
        df["pub_date"] = pd.to_datetime(df["pub_date"], errors="coerce")
        df = df.dropna(subset=["pub_date"]).sort_values("pub_date")
        if not df.empty:
            reports[code] = df
    return reports


def compute_stock_signal_as_of(reports_df: pd.DataFrame, cutoff: pd.Timestamp) -> dict | None:
    """截至cutoff的研报信号（只用publishDate<=cutoff的研报）。"""
    sub = reports_df[reports_df["pub_date"] <= cutoff]
    if sub.empty:
        return None

    n = len(sub)
    scores = sub["signal_score"].values
    ratings = sub["rating_score"].values
    eps_vals = sub[sub["eps"] > 0]["eps"].values

    # EPS修订：最近两份
    recent_eps = sub[sub["eps"] > 0].tail(2)["eps"].values
    eps_revision = 0
    if len(recent_eps) >= 2:
        eps_revision = (recent_eps[-1] - recent_eps[0]) / recent_eps[0] * 100

    avg_rating = float(np.mean(ratings))
    cover_count = sub["broker"].nunique()
    consensus = avg_rating * (1 + 0.1 * min(cover_count, 10))

    # 近30天研报数（相对cutoff）
    days_old = (cutoff - sub["pub_date"]).dt.days
    recent_30d = int((days_old <= 30).sum())

    # 时效衰减（相对cutoff，不是today）
    days_arr = days_old.values.astype(float)
    recency_arr = np.where(days_arr <= 30, 1.0,
                  np.where(days_arr <= 90, 0.7,
                  np.where(days_arr <= 180, 0.4, 0.2)))
    weighted_scores = scores * recency_arr

    return {
        "avg_signal": round(float(np.mean(weighted_scores)), 3),
        "avg_rating": round(avg_rating, 3),
        "consensus": round(consensus, 3),
        "eps_revision_pct": round(eps_revision, 2),
        "cover_brokers": cover_count,
        "recent_30d": recent_30d,
        "report_count": n,
        "report_composite": round(
            float(np.mean(weighted_scores)) * (1 + consensus / 10)
            * (1 + min(cover_count, 10) / 10), 4
        ),
    }


def build_monthly_factors(
    raw_reports: dict[str, pd.DataFrame],
    holdings: pd.DataFrame,
    month_ends: list[pd.Timestamp],
) -> pd.DataFrame:
    """逐月：切片研报→算stock signal→加权到基金。"""
    signal_keys = ["avg_signal", "avg_rating", "consensus", "eps_revision_pct",
                   "cover_brokers", "recent_30d", "report_count"]

    rows = []
    for me in month_ends:
        # 每月末的stock signals
        stock_signals = {}
        for code, rdf in raw_reports.items():
            sig = compute_stock_signal_as_of(rdf, me)
            if sig:
                stock_signals[code] = sig

        if not stock_signals:
            continue

        # 按基金加权
        for fund_code, group in holdings.groupby("fund_code"):
            total_w = group["weight_pct"].sum()
            if total_w < 1e-8:
                continue

            weighted = {k: 0.0 for k in signal_keys}
            has_signal = False

            for _, row in group.iterrows():
                code = str(row["stock_code"]).zfill(6)
                w = row["weight_pct"] / total_w
                if code in stock_signals:
                    sig = stock_signals[code]
                    for k in signal_keys:
                        val = sig.get(k, 0)
                        if val is None:
                            val = 0
                        weighted[k] += w * float(val)
                    has_signal = True

            if has_signal:
                r = {"month": me.strftime("%Y-%m"), "fund_code": fund_code}
                for k, v in weighted.items():
                    r[f"report_{k}"] = round(v, 4)
                r["report_composite"] = round(
                    weighted["avg_signal"] * (1 + weighted["consensus"] / 10)
                    * (1 + min(weighted["cover_brokers"], 10) / 10), 4
                )
                rows.append(r)

    return pd.DataFrame(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--start", type=str, default="2020-01", help="起始月份 YYYY-MM")
    args = parser.parse_args()

    print("加载原始研报...")
    raw_reports = load_raw_reports()
    print(f"  {len(raw_reports)} 只股票有原始研报")

    if not raw_reports:
        print("无原始研报，请先跑 python scripts/fund_report_factor.py")
        return

    # 找研报时间范围
    all_dates = []
    for rdf in raw_reports.values():
        all_dates.extend(rdf["pub_date"].tolist())
    min_date = min(all_dates)
    max_date = max(all_dates)
    print(f"  研报时间范围: {min_date.date()} ~ {max_date.date()}")

    # 加载持仓（季度快照，回测中用最近的季度持仓）
    print("加载持仓...")
    holdings = pd.read_csv(HOLDING_CACHE, dtype={"fund_code": str, "stock_code": str})
    holdings["stock_code"] = holdings["stock_code"].str.zfill(6)
    print(f"  {holdings['fund_code'].nunique()} 只基金, {len(holdings)} 条记录")

    # 生成月末序列
    start = pd.Timestamp(args.start)
    end = pd.Timestamp(max_date)
    month_ends = pd.date_range(start=start, end=end, freq="ME")
    print(f"  月份范围: {month_ends[0].strftime('%Y-%m')} ~ {month_ends[-1].strftime('%Y-%m')} ({len(month_ends)}月)")

    # 逐月计算
    print("逐月计算研报因子...")
    result = build_monthly_factors(raw_reports, holdings, month_ends)
    print(f"  结果: {len(result)} 行, {result['fund_code'].nunique()} 只基金, {result['month'].nunique()} 个月")

    if result.empty:
        print("无数据，退出")
        return

    # 保存
    result.to_csv(OUTPUT, index=False)
    print(f"  保存: {OUTPUT}")

    # 统计
    print(f"\n{'='*60}")
    print(f"  月度研报因子统计")
    print(f"{'='*60}")
    months = sorted(result["month"].unique())
    print(f"  月份: {months[0]} ~ {months[-1]} ({len(months)}月)")
    print(f"  基金数/月: {result.groupby('month')['fund_code'].nunique().mean():.0f}")

    for col in [c for c in result.columns if c.startswith("report_")]:
        vals = result[col]
        print(f"  {col:<25s} mean={vals.mean():>+.4f}  std={vals.std():.4f}")

    # 月度覆盖率
    print(f"\n  月度覆盖率：")
    for m in months[-6:]:
        sub = result[result["month"] == m]
        print(f"    {m}: {sub['fund_code'].nunique()} 只基金")


if __name__ == "__main__":
    main()
