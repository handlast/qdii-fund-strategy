"""研报→基金因子管道：基金持仓×股票研报信号→基金层面研报因子。

流程：
1. 拉基金持仓（重仓股+占比）
2. 批量拉股票研报信号（复用batch_reports.py）
3. 按持仓权重加权 → 基金层面研报因子
4. 存CSV供滚动窗口测试使用

用法：
    python scripts/fund_report_factor.py              # 拉全部
    python scripts/fund_report_factor.py --top 5      # 每基金只取前5重仓
    python scripts/fund_report_factor.py --no-fetch   # 不拉新研报，只用缓存
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

DATA_DIR = _ROOT / "data" / "historical"
REPORT_DIR = _ROOT / "data" / "reports"
HOLDING_CACHE = REPORT_DIR / "fund_holdings.csv"
SIGNAL_CACHE = REPORT_DIR / "stock_signals.csv"
RAW_REPORTS_DIR = REPORT_DIR / "raw"
FUND_REPORT_FACTOR = DATA_DIR / "fund_report_factors.csv"
FINANCIAL_CACHE = REPORT_DIR / "stock_financials.csv"

# 复用 batch_reports 的量化逻辑
from tools.batch_reports import _fetch_reports_first_page, quantify_stock

# qstock财报列索引映射（列名是中文乱码，用索引更可靠）
# 索引: 英文key（来自 qstock.stock_indicator 返回的34列）
QSTOCK_COL_INDEX = {
    0: "date",
    1: "eps",
    2: "bps",
    3: "cash_ps",
    7: "net_profit",
    8: "revenue",
    9: "roe",
    10: "gross_margin",
    11: "roe_diluted",
    12: "roa",
    17: "current_ratio",
    18: "quick_ratio",
    26: "debt_ratio",
}


# ── 1. 拉基金持仓 ──────────────────────────────────────────────────────


def fetch_fund_holdings(codes: list[str], top_n: int = 10) -> pd.DataFrame:
    """拉取基金重仓股持仓。缓存到本地。"""
    if HOLDING_CACHE.exists():
        cached = pd.read_csv(HOLDING_CACHE, dtype={"fund_code": str, "stock_code": str})
        cached["stock_code"] = cached["stock_code"].str.zfill(6)
        print(f"  持仓缓存: {len(cached)} 条, {cached['fund_code'].nunique()} 只基金")
        return cached

    import akshare as ak
    rows = []
    failed = []
    for i, code in enumerate(codes):
        try:
            df = ak.fund_portfolio_hold_em(symbol=code, date="2025")
            if df is not None and not df.empty:
                for _, row in df.iterrows():
                    stock_code = str(row.iloc[1]).strip()    # 股票代码
                    stock_name = str(row.iloc[2]).strip()    # 股票名称
                    pct = pd.to_numeric(row.iloc[3], errors="coerce")  # 占净值比
                    if pd.notna(pct) and pct > 0:
                        rows.append({
                            "fund_code": code,
                            "stock_code": stock_code,
                            "stock_name": stock_name,
                            "weight_pct": float(pct),
                        })
        except Exception:
            failed.append(code)
        if (i + 1) % 20 == 0:
            print(f"  进度: {i+1}/{len(codes)}, 成功持仓: {len(rows)}")
        time.sleep(0.3)

    if failed:
        print(f"  失败: {len(failed)} 只")

    df = pd.DataFrame(rows)
    if not df.empty:
        # 每基金只保留top_n
        df = df.sort_values("weight_pct", ascending=False)
        df = df.groupby("fund_code").head(top_n)
        df.to_csv(HOLDING_CACHE, index=False)
        print(f"  保存: {len(df)} 条, {df['fund_code'].nunique()} 只基金")
    return df


# ── 2. 拉股票研报信号 ──────────────────────────────────────────────────


def fetch_stock_signals(stock_codes: list[str], use_cache: bool = True) -> dict[str, dict]:
    """批量拉取股票研报信号。缓存到本地。"""
    if use_cache and SIGNAL_CACHE.exists():
        df = pd.read_csv(SIGNAL_CACHE, dtype={"code": str})
        df["code"] = df["code"].str.zfill(6)
        signals = {}
        for _, row in df.iterrows():
            signals[row["code"]] = row.to_dict()
        print(f"  研报信号缓存: {len(signals)} 只股票")
        return signals

    print(f"  拉取 {len(stock_codes)} 只股票的研报信号...")
    signals = {}
    for i, code in enumerate(stock_codes):
        items = _fetch_reports_first_page(code)
        result = quantify_stock(code, items)
        if result.get("report_count", 0) > 0:
            signals[code] = result
        if (i + 1) % 50 == 0:
            print(f"  进度: {i+1}/{len(stock_codes)}, 有信号: {len(signals)}")
        time.sleep(0.2)

    # 缓存
    if signals:
        rows = []
        for code, sig in signals.items():
            row = {k: v for k, v in sig.items() if k != "reports"}
            rows.append(row)
        pd.DataFrame(rows).to_csv(SIGNAL_CACHE, index=False)
        print(f"  保存: {len(signals)} 只股票信号")
    return signals


# ── 2b. 拉股票财报指标（qstock）──────────────────────────────────────────────


def fetch_stock_financials(stock_codes: list[str], use_cache: bool = True) -> dict[str, list[dict]]:
    """批量拉取股票财报指标（qstock.stock_indicator）。缓存到本地。

    返回: {code: [{date, eps, roe, revenue, ...}, ...]} 按报告期倒序。
    """
    if use_cache and FINANCIAL_CACHE.exists():
        df = pd.read_csv(FINANCIAL_CACHE, dtype={"code": str})
        df["code"] = df["code"].str.zfill(6)
        result = {}
        for code, group in df.groupby("code"):
            result[code] = group.drop(columns=["code"]).to_dict("records")
        print(f"  财报缓存: {len(result)} 只股票")
        return result

    import qstock as qs

    print(f"  拉取 {len(stock_codes)} 只股票的财报指标...")
    result = {}
    failed = 0
    for i, code in enumerate(stock_codes):
        try:
            df = qs.stock_indicator(code)
            if df is None or df.empty:
                continue
            # 用索引映射列名（列名是中文乱码）
            records = []
            for _, row in df.iterrows():
                rec = {}
                for idx, key in QSTOCK_COL_INDEX.items():
                    if idx < len(row):
                        val = row.iloc[idx]
                        rec[key] = val
                records.append(rec)
            if records and records[0].get("date"):
                result[code] = records
        except Exception:
            failed += 1
        if (i + 1) % 20 == 0:
            print(f"  进度: {i+1}/{len(stock_codes)}, 有财报: {len(result)}, 失败: {failed}")

    # 缓存（只保存最新一期）
    if result:
        rows = []
        for code, records in result.items():
            if records:
                row = {"code": code, **records[0]}  # 最新一期
                rows.append(row)
        pd.DataFrame(rows).to_csv(FINANCIAL_CACHE, index=False)
        print(f"  保存: {len(rows)} 只股票财报")
    return result


def fetch_and_save_raw_reports(stock_codes: list[str]) -> dict[str, list[dict]]:
    """拉取原始研报并保存（含publishDate），供月度回溯用。"""
    RAW_REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    all_reports = {}

    for i, code in enumerate(stock_codes):
        cache_file = RAW_REPORTS_DIR / f"{code}.csv"
        if cache_file.exists():
            df = pd.read_csv(cache_file, dtype={"code": str})
            all_reports[code] = df.to_dict("records")
            continue

        items = _fetch_reports_first_page(code)
        if not items:
            continue

        from tools.batch_reports import quantify_report
        rows = []
        for item in items:
            qr = quantify_report(item)
            rows.append({
                "code": code,
                "pub_date": qr["pub_date"],
                "title": qr["title"],
                "rating_score": qr["rating_score"],
                "signal_score": qr["signal_score"],
                "broker": qr["broker"],
                "broker_weight": qr["broker_weight"],
                "keyword_score": qr["keyword_score"],
                "recency": qr["recency"],
                "eps": qr["eps"],
            })

        if rows:
            pd.DataFrame(rows).to_csv(cache_file, index=False)
            all_reports[code] = rows

        if (i + 1) % 50 == 0:
            print(f"  进度: {i+1}/{len(stock_codes)}, 有研报: {len(all_reports)}")
        time.sleep(0.2)

    print(f"  原始研报: {len(all_reports)} 只股票")
    return all_reports


# ── 3. 映射到基金层面 ──────────────────────────────────────────────────


def compute_fund_report_factors(
    holdings: pd.DataFrame,
    stock_signals: dict[str, dict],
) -> pd.DataFrame:
    """按持仓权重加权，生成基金层面研报因子。"""
    fund_factors = []
    signal_keys = ["avg_signal", "avg_rating", "consensus", "eps_revision_pct",
                   "cover_brokers", "recent_30d", "report_count"]

    for fund_code, group in holdings.groupby("fund_code"):
        # 按权重归一化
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
            row = {"fund_code": fund_code}
            # 加前缀区分研报因子
            for k, v in weighted.items():
                row[f"report_{k}"] = round(v, 4)
            # 综合研报分 = 信号×共识×覆盖度
            row["report_composite"] = round(
                weighted["avg_signal"] * (1 + weighted["consensus"] / 10)
                * (1 + min(weighted["cover_brokers"], 10) / 10), 4
            )
            fund_factors.append(row)

    return pd.DataFrame(fund_factors)


# ── 3b. 财报因子映射到基金层面 ────────────────────────────────────────────


FINANCIAL_KEYS = ["eps", "roe", "roa", "gross_margin", "net_profit_yoy",
                  "revenue", "debt_ratio", "current_ratio"]


def compute_fund_financial_factors(
    holdings: pd.DataFrame,
    stock_financials: dict[str, list[dict]],
) -> pd.DataFrame:
    """按持仓权重加权，生成基金层面财报因子。"""
    fund_factors = []

    for fund_code, group in holdings.groupby("fund_code"):
        total_w = group["weight_pct"].sum()
        if total_w < 1e-8:
            continue

        weighted = {k: 0.0 for k in FINANCIAL_KEYS}
        has_data = False

        for _, row in group.iterrows():
            code = str(row["stock_code"]).zfill(6)
            w = row["weight_pct"] / total_w
            if code not in stock_financials:
                continue
            records = stock_financials[code]
            if not records:
                continue
            latest = records[0]  # 最新一期
            for k in FINANCIAL_KEYS:
                val = latest.get(k)
                if val is not None and str(val) not in ("", "--", "nan"):
                    try:
                        weighted[k] += w * float(val)
                    except (ValueError, TypeError):
                        pass
            has_data = True

        if has_data:
            row = {"fund_code": fund_code}
            for k, v in weighted.items():
                row[f"fin_{k}"] = round(v, 4)
            fund_factors.append(row)

    return pd.DataFrame(fund_factors)


# ── 主流程 ──────────────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--top", type=int, default=10, help="每基金取前N重仓")
    parser.add_argument("--no-fetch", action="store_true", help="不拉新数据，只用缓存")
    args = parser.parse_args()

    # 加载基金池
    universe = pd.read_csv(DATA_DIR / "funds_universe.csv")
    universe["code6"] = universe["code"].astype(str).str.zfill(6)
    policy_funds = universe[universe["type"].isin(["policy_other", "policy_消费"])]["code6"].tolist()
    all_funds = universe["code6"].tolist()
    print(f"基金池: 全部 {len(all_funds)}, 政策红利 {len(policy_funds)}")

    # 1. 持仓
    print("\n[1/4] 拉基金持仓...")
    holdings = fetch_fund_holdings(all_funds, top_n=args.top)
    if holdings.empty:
        print("无持仓数据，退出")
        return

    # 2. 股票研报信号 + 保存原始研报
    print("\n[2/4] 拉股票研报信号...")
    # 只取A股代码（6位数字，0/3/6开头），排除港股/美股
    all_codes = holdings["stock_code"].unique().tolist()
    stock_codes = [c for c in all_codes if len(c) == 6 and c[0] in ("0", "3", "6")]
    print(f"  持仓股票: {len(all_codes)}, A股: {len(stock_codes)}")
    stock_signals = fetch_stock_signals(stock_codes, use_cache=args.no_fetch)
    print(f"  有信号: {len(stock_signals)} 只")

    # 保存原始研报（供月度回溯用）
    if not args.no_fetch:
        print("\n  保存原始研报（供月度回溯）...")
        fetch_and_save_raw_reports(stock_codes)

    # 3. 股票财报指标
    print("\n[3/4] 拉股票财报指标（qstock）...")
    stock_financials = fetch_stock_financials(stock_codes, use_cache=args.no_fetch)
    print(f"  有财报: {len(stock_financials)} 只")

    # 4. 映射到基金
    print("\n[4/4] 计算基金层面因子...")
    report_factors = compute_fund_report_factors(holdings, stock_signals)
    fin_factors = compute_fund_financial_factors(holdings, stock_financials)
    print(f"  有研报因子: {len(report_factors)} 只")
    print(f"  有财报因子: {len(fin_factors)} 只")

    # 合并研报+财报因子
    if not report_factors.empty and not fin_factors.empty:
        fund_factors = report_factors.merge(fin_factors, on="fund_code", how="outer")
    elif not report_factors.empty:
        fund_factors = report_factors
    elif not fin_factors.empty:
        fund_factors = fin_factors
    else:
        print("无数据，退出")
        return

    # 填充缺失值
    fund_factors = fund_factors.fillna(0)

    # 保存
    fund_factors.to_csv(FUND_REPORT_FACTOR, index=False)
    print(f"  保存: {FUND_REPORT_FACTOR}")

    # 统计
    print(f"\n{'='*60}")
    print(f"  基金研报因子统计")
    print(f"{'='*60}")
    for col in fund_factors.columns:
        if col == "fund_code":
            continue
        vals = fund_factors[col]
        print(f"  {col:<25s} mean={vals.mean():>+.4f}  std={vals.std():.4f}  "
              f"min={vals.min():>+.4f}  max={vals.max():>+.4f}")

    # Top基金
    print(f"\n  研报综合分 Top-10：")
    top10 = fund_factors.nlargest(10, "report_composite")
    for _, row in top10.iterrows():
        name = universe.loc[universe["code6"] == row["fund_code"], "name"].values
        name = name[0] if len(name) > 0 else "?"
        print(f"    {row['fund_code']}  {name:<20s}  composite={row['report_composite']:>+.4f}")


if __name__ == "__main__":
    main()
