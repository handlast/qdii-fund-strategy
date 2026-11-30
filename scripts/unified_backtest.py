"""统一回测：连接选基+政策池+定投三框架。

逻辑：
1. 政策信号 → 活跃行业
2. 行业密度 → 增强行业判断
3. NAV因子 → 基金质量评分
4. 行业内选基 → Top-K
5. 市场状态 → 仓位调节（normal/strong_bull/panic）
6. 交易成本扣除
7. 对比：统一策略 vs 纯选基 vs 纯政策池 vs 基准

用法：
    python scripts/unified_backtest.py
    python scripts/unified_backtest.py --top 5 --cost-bps 20 --regime-window 60
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.metrics import (
    DEFAULT_RETURN_BASIS,
    NavBasisError,
    validate_research_nav_aggregation_contract,
)
from scripts._backtest_common import (
    QDII_KEYWORDS, FUND_SECTOR_KEYWORDS,
    load_universe, load_nav_strict, classify_fund_sector, get_monthly_return,
    month_end, compute_quality_scores_normalized,
)

DAILY_FACTOR_DIR = DATA_DIR / "factor" / "daily"
SECTOR_DENSITY_DIR = DAILY_FACTOR_DIR / "sector_density"
LEGACY_REPORT_SOURCE = "研报聚合"

# 市场状态仓位系数
REGIME_POSITION: dict[str, float] = {
    "normal": 1.0,
    "strong_bull": 0.7,   # 牛市减仓（估值高）
    "panic": 0.3,          # 恐慌减仓
}
BACKTEST_METADATA: dict[str, object] = {
    "backtest_credibility": "blocked",
    "source_approval_status": "not_approved",
    "gate_unlock": False,
    "production_allowed": False,
    "research_only": True,
}


# ── 信号加载 ──────────────────────────────────────────────────────────────────


def get_policy_sectors(month_str: str) -> list[str]:
    """从政策信号提取活跃行业。"""
    sectors: set[str] = set()
    for f in sorted(DAILY_FACTOR_DIR.glob(f"{month_str[:4]}-{month_str[5:]}*.json")):
        if f.name == "dynamic_pool.json":
            continue
        try:
            data = json.loads(f.read_text("utf-8"))
            for item in data.get("items", []):
                if item.get("source") == LEGACY_REPORT_SOURCE:
                    continue
                cls = item.get("classification", "")
                if cls in ("confirmed_real", "likely_real"):
                    sectors.update(item.get("sectors", []))
        except Exception:
            pass
    return sorted(sectors)


def get_density_sectors(month_str: str, threshold: float = 0.05) -> list[str]:
    """从行业密度信号提取热门行业。"""
    sectors: set[str] = set()
    if not SECTOR_DENSITY_DIR.exists():
        return []

    by_sector: dict[str, list[float]] = {}
    for f in sorted(SECTOR_DENSITY_DIR.glob(f"{month_str[:4]}-{month_str[5:]}*.json")):
        try:
            data = json.loads(f.read_text("utf-8"))
            for sec in data.get("sectors", []):
                s = sec.get("sector", "")
                heat = sec.get("heat_7d", 0)
                if s and heat > 0:
                    by_sector.setdefault(s, []).append(float(heat))
        except Exception:
            pass

    for sector, vals in by_sector.items():
        if np.mean(vals) >= threshold:
            for cn_name, keywords in FUND_SECTOR_KEYWORDS.items():
                if sector in keywords or sector == cn_name:
                    sectors.add(cn_name)
    return sorted(sectors)


def classify_market_regime(nav_series: pd.Series, window: int = 60) -> str:
    """简单市场状态分类（基于近期收益和波动）。

    Args:
        nav_series: 市场指数NAV。
        window: 回看窗口。

    Returns:
        "normal", "strong_bull", "panic"。
    """
    if len(nav_series) < window:
        return "normal"
    recent = nav_series.iloc[-window:]
    ret_60d = float(recent.iloc[-1] / recent.iloc[0] - 1)
    vol = float(recent.pct_change().dropna().std() * np.sqrt(252))

    if ret_60d > 0.15 and vol < 0.25:
        return "strong_bull"
    if ret_60d < -0.10 or vol > 0.35:
        return "panic"
    return "normal"


# ── 池构建 ────────────────────────────────────────────────────────────────────


def build_unified_pool(
    universe: pd.DataFrame,
    nav_cache: dict[str, pd.Series],
    active_sectors: list[str],
    as_of: pd.Timestamp,
    top_k: int,
    quality_scores: dict[str, float] | None = None,
) -> list[str]:
    """统一池：行业筛选 → 质量评分 → Top-K。

    Args:
        universe: 基金universe。
        nav_cache: NAV缓存。
        active_sectors: 活跃行业。
        as_of: 截止日期。
        top_k: 选几只。
        quality_scores: 预计算的质量评分。

    Returns:
        选中的基金代码列表。
    """
    # Step 1: 行业筛选
    candidates: list[str] = []
    for _, row in universe.iterrows():
        name = str(row["name"])
        code = str(row["code6"])
        if any(kw in name for kw in QDII_KEYWORDS):
            continue
        if not active_sectors:
            # 无信号 → 全部A股
            candidates.append(code)
        else:
            sector = classify_fund_sector(name)
            if sector in active_sectors:
                candidates.append(code)

    if not candidates:
        return []

    # Step 2: 质量评分（百分位归一化）
    if quality_scores is None:
        quality_scores = compute_quality_scores_normalized(nav_cache, candidates, as_of)

    scored = [(c, quality_scores.get(c, -1.0)) for c in candidates if c in nav_cache]
    scored.sort(key=lambda x: x[1], reverse=True)

    # Step 3: Top-K
    return [c for c, _ in scored[:top_k]]


# ── 回测核心 ──────────────────────────────────────────────────────────────────


def run_unified_backtest(
    top_k: int = 5,
    cost_bps: float = 20.0,
    regime_window: int = 60,
    density_threshold: float = 0.05,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> pd.DataFrame:
    """统一回测。

    Args:
        top_k: 每期选几只。
        cost_bps: 交易成本（基点）。
        regime_window: 市场状态回看窗口。
        density_threshold: 行业密度阈值。

    Returns:
        回测结果DataFrame。
    """
    universe = load_universe()
    if universe.empty:
        print("[ERROR] 无基金池数据")
        return pd.DataFrame()

    # 加载NAV
    nav_cache: dict[str, pd.Series] = {}
    for _, row in universe.iterrows():
        code = str(row["code6"])
        try:
            nav = load_nav_strict(code, return_basis=return_basis)
        except Exception as exc:
            print(f"nav_contract_rejected {code}: {exc}")
            continue
        if nav is not None:
            nav_cache[code] = nav
    print(f"基金池: {len(universe)} 只, 有NAV: {len(nav_cache)} 只")

    # 加载市场NAV（用第一只基金近似市场，或用沪深300）
    # 这里用全部基金等权NAV近似市场
    all_navs = list(nav_cache.values())
    if not all_navs:
        print("[ERROR] 无NAV数据")
        return pd.DataFrame()
    try:
        nav_contract = validate_research_nav_aggregation_contract(
            nav_cache,
            context="scripts.unified_backtest",
        )
    except NavBasisError as exc:
        print(f"[ERROR] NAV contract rejected: {exc}")
        return pd.DataFrame()

    # 提取有政策信号的月份
    policy_months: dict[str, list[str]] = {}
    for f in sorted(DAILY_FACTOR_DIR.glob("*.json")):
        if f.name == "dynamic_pool.json":
            continue
        try:
            data = json.loads(f.read_text("utf-8"))
            dt = data.get("date", f.stem)
            month_str = dt[:7]
            sectors: set[str] = set()
            for item in data.get("items", []):
                if item.get("source") == LEGACY_REPORT_SOURCE:
                    continue
                cls = item.get("classification", "")
                if cls in ("confirmed_real", "likely_real"):
                    sectors.update(item.get("sectors", []))
            if month_str not in policy_months:
                policy_months[month_str] = []
            policy_months[month_str].extend(sectors)
        except Exception:
            pass
    for k in policy_months:
        policy_months[k] = sorted(set(policy_months[k]))

    if not policy_months:
        print("[WARN] 无政策信号数据")
        return pd.DataFrame()

    print(f"政策信号月份: {len(policy_months)}")

    # 回测
    cost_rate = cost_bps / 10000
    results: list[dict] = []
    prev_pool: set[str] = set()

    for month_str, policy_sectors in sorted(policy_months.items()):
        year, month = int(month_str[:4]), int(month_str[5:7])

        # 1. 活跃行业 = 政策 + 密度
        density_sectors = get_density_sectors(month_str, density_threshold)
        active_sectors = sorted(set(policy_sectors) | set(density_sectors))

        # 2. 市场状态
        signal_end = month_end(year, month)
        # 用全部基金等权NAV近似市场
        market_navs = []
        for nav in nav_cache.values():
            sub = nav[nav.index <= signal_end]
            if len(sub) >= regime_window:
                market_navs.append(sub.iloc[-regime_window:])
        if market_navs:
            # 等权平均
            min_len = min(len(n) for n in market_navs)
            avg_arr = np.mean([n.values[-min_len:] for n in market_navs], axis=0)
            market_series = pd.Series(avg_arr)
            regime = classify_market_regime(market_series, regime_window)
        else:
            regime = "normal"

        position_pct = REGIME_POSITION.get(regime, 1.0)

        # 3. 质量评分（百分位归一化）
        all_codes = list(nav_cache.keys())
        quality_scores = compute_quality_scores_normalized(nav_cache, all_codes, signal_end)

        # 4. 选基
        selected = build_unified_pool(
            universe, nav_cache, active_sectors, signal_end, top_k, quality_scores
        )
        if not selected:
            continue

        # 5. 下月收益
        next_month = month + 1
        next_year = year
        if next_month > 12:
            next_month = 1
            next_year += 1

        returns: list[float] = []
        for code in selected:
            nav = nav_cache.get(code)
            if nav is None:
                continue
            ret = get_monthly_return(
                nav,
                next_year,
                next_month,
                return_basis=return_basis,
            )
            if ret is not None:
                returns.append(ret)

        if not returns:
            continue

        # 6. 交易成本
        current_set = set(selected)
        new_buys = current_set - prev_pool
        sells = prev_pool - current_set
        n_trades = len(new_buys) + len(sells)
        turnover = n_trades / max(len(current_set), 1)
        trade_cost_pct = turnover * cost_rate * 100

        # 7. 统一策略收益 = 选基收益 × 仓位 - 成本
        raw_return = np.mean(returns) * 100
        unified_return = raw_return * position_pct - trade_cost_pct

        # 8. 对比策略
        # 纯选基（无仓位调节）
        selection_return = raw_return - trade_cost_pct
        # 纯政策池（等权行业，不选基）
        all_sector_returns: list[float] = []
        for _, row in universe.iterrows():
            name = str(row["name"])
            code = str(row["code6"])
            if any(kw in name for kw in QDII_KEYWORDS):
                continue
            if active_sectors:
                sector = classify_fund_sector(name)
                if sector not in active_sectors:
                    continue
            nav = nav_cache.get(code)
            if nav is None:
                continue
            ret = get_monthly_return(
                nav,
                next_year,
                next_month,
                return_basis=return_basis,
            )
            if ret is not None:
                all_sector_returns.append(ret)
        policy_return = np.mean(all_sector_returns) * 100 if all_sector_returns else 0.0

        # 基准（全部A股基金等权）
        all_returns: list[float] = []
        for code in nav_cache:
            nav = nav_cache[code]
            ret = get_monthly_return(
                nav,
                next_year,
                next_month,
                return_basis=return_basis,
            )
            if ret is not None:
                all_returns.append(ret)
        benchmark_return = np.mean(all_returns) * 100 if all_returns else 0.0

        results.append({
            "month": month_str,
            "active_sectors": ", ".join(active_sectors) or "全池",
            "regime": regime,
            "position": f"{position_pct:.0%}",
            "unified": round(unified_return, 2),
            "selection": round(selection_return, 2),
            "policy": round(policy_return, 2),
            "benchmark": round(benchmark_return, 2),
            "n_selected": len(selected),
            "turnover": round(turnover, 2),
            "cost": round(trade_cost_pct, 3),
            **BACKTEST_METADATA,
        })

        prev_pool = current_set

    result = pd.DataFrame(results)
    result.attrs.update({
        "return_basis": return_basis,
        "nav_contract": nav_contract,
        **BACKTEST_METADATA,
    })
    return result


# ── 报告 ──────────────────────────────────────────────────────────────────────


def print_report(df: pd.DataFrame) -> None:
    if df.empty:
        print("无回测数据")
        return

    print(f"\n{'='*100}")
    print(f"  统一回测：选基 × 政策池 × 市场状态")
    print(f"{'='*100}")
    print("  BACKTEST_CREDIBILITY_BLOCKED")
    print("  source_approval_status=not_approved")
    print("  gate_unlock=False")
    print("  production_allowed=False")
    print("  research_only=True")
    print(f"\n  {'月份':<10s} {'行业':<20s} {'状态':<10s} {'统一':>7s} {'选基':>7s} {'政策池':>7s} {'基准':>7s}")
    print(f"  {'-'*85}")

    for _, r in df.iterrows():
        print(f"  {r['month']:<10s} {r['active_sectors']:<20s} {r['regime']:<10s} "
              f"{r['unified']:>+6.1f}% {r['selection']:>+6.1f}% {r['policy']:>+6.1f}% {r['benchmark']:>+6.1f}%")

    # 汇总
    def _cum(returns: list[float]) -> float:
        return (np.prod([1 + r / 100 for r in returns]) - 1) * 100

    unified_cum = _cum(df["unified"].tolist())
    selection_cum = _cum(df["selection"].tolist())
    policy_cum = _cum(df["policy"].tolist())
    benchmark_cum = _cum(df["benchmark"].tolist())

    print(f"\n  汇总 ({len(df)} 个月):")
    print(f"    统一策略:  {unified_cum:>+.1f}%")
    print(f"    纯选基:    {selection_cum:>+.1f}%")
    print(f"    纯政策池:  {policy_cum:>+.1f}%")
    print(f"    基准:      {benchmark_cum:>+.1f}%")
    print()
    print(f"    统一 vs 基准: {unified_cum - benchmark_cum:>+.1f}%")
    print(f"    统一 vs 选基: {unified_cum - selection_cum:>+.1f}%")
    print(f"    统一 vs 政策: {unified_cum - policy_cum:>+.1f}%")

    # 胜率
    unified_win = (df["unified"] > df["benchmark"]).mean()
    selection_win = (df["selection"] > df["benchmark"]).mean()
    print(f"\n    统一胜率: {unified_win:.0%}")
    print(f"    选基胜率: {selection_win:.0%}")


# ── 主入口 ────────────────────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser(description="统一回测：选基×政策池×市场状态")
    parser.add_argument("--top", type=int, default=5, help="每期选几只")
    parser.add_argument("--cost-bps", type=float, default=20.0, help="交易成本(基点)")
    parser.add_argument("--regime-window", type=int, default=60, help="市场状态回看窗口")
    parser.add_argument("--density-threshold", type=float, default=0.05, help="行业密度阈值")
    args = parser.parse_args()

    df = run_unified_backtest(
        top_k=args.top,
        cost_bps=args.cost_bps,
        regime_window=args.regime_window,
        density_threshold=args.density_threshold,
        return_basis=DEFAULT_RETURN_BASIS,
    )
    print_report(df)

    if not df.empty:
        out_dir = _ROOT / "results"
        out_dir.mkdir(exist_ok=True)
        df.to_csv(out_dir / "unified_backtest.csv", index=False)
        print(f"\n  保存: {out_dir / 'unified_backtest.csv'}")


if __name__ == "__main__":
    main()
