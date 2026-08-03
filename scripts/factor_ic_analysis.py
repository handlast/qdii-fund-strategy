"""因子IC分析：计算各因子与下月收益的Rank IC。

用法：
    python scripts/factor_ic_analysis.py --top 10 --months 6
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.factor_utils import ALL_FACTOR_DIRECTION, compute_nav_factors, load_static_factors
from scripts._backtest_common import (
    DEFAULT_RETURN_BASIS,
    FUND_SECTOR_KEYWORDS,
    QDII_KEYWORDS,
    classify_fund_sector,
    get_monthly_return as shared_get_monthly_return,
    load_holdings,
    load_nav_strict,
    load_universe,
    build_research_run_manifest,
    versioned_research_output_dir,
    write_research_run_manifest,
)

NAV_DIR = DATA_DIR / "historical" / "nav"
HOLDINGS_FILE = DATA_DIR / "reports" / "fund_holdings.csv"


def get_monthly_return(
    nav: pd.Series,
    year: int,
    month: int,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> float | None:
    return shared_get_monthly_return(
        nav,
        year,
        month,
        return_basis=return_basis,
    )


def compute_ic_for_month(
    nav_cache: dict[str, pd.Series],
    universe: dict[str, pd.DataFrame],
    signal_month: str,
    sector: str | None = None,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> dict[str, float]:
    """计算单月各因子的IC值。

    IC = Spearman rank correlation(因子值, 下月收益)

    Args:
        nav_cache: NAV缓存。
        universe: 基金universe DataFrame。
        signal_month: 信号月 "YYYY-MM"。
        sector: 限定行业，None表示全池。

    Returns:
        {因子名: IC值} 字典。
    """
    parts = signal_month.split("-")
    year, month = int(parts[0]), int(parts[1])
    as_of = pd.Timestamp(f"{signal_month}-01") + pd.offsets.MonthEnd(0)

    # 下月
    next_month = month + 1
    next_year = year
    if next_month > 12:
        next_month = 1
        next_year += 1

    factor_values: dict[str, list[float]] = {}
    forward_returns: list[float] = []
    valid_codes: list[str] = []

    for _, row in universe.iterrows():
        name = str(row.get("name", ""))
        code = str(row["code6"])

        # 行业过滤
        if sector:
            fund_sector = classify_fund_sector(name)
            if fund_sector != sector:
                continue

        # 跳过QDII
        if any(kw in name for kw in QDII_KEYWORDS):
            continue

        nav = nav_cache.get(code)
        if nav is None:
            continue

        # 因子值（截至信号月末）
        sub = nav[nav.index <= as_of]
        if len(sub) < 252:
            continue

        factors = compute_nav_factors(sub.values)
        if not factors:
            continue

        # 下月收益
        ret = get_monthly_return(
            nav,
            next_year,
            next_month,
            return_basis=return_basis,
        )
        if ret is None:
            continue

        valid_codes.append(code)
        forward_returns.append(ret)
        for fname, fval in factors.items():
            factor_values.setdefault(fname, []).append(fval)

    if len(valid_codes) < 10:
        return {}

    # Rank IC = Spearman correlation
    results: dict[str, float] = {}
    ret_arr = np.array(forward_returns)
    for fname, fvals in factor_values.items():
        farr = np.array(fvals)
        if np.std(farr) < 1e-10:
            continue
        # Spearman = Pearson of ranks
        rank_factor = pd.Series(farr).rank().values
        rank_return = pd.Series(ret_arr).rank().values
        ic = float(np.corrcoef(rank_factor, rank_return)[0, 1])
        results[fname] = ic

    return results


def run_ic_analysis(
    months_back: int = 6,
    sector: str | None = None,
    min_funds: int = 10,
) -> pd.DataFrame:
    """运行IC分析。

    Args:
        months_back: 回溯月数。
        sector: 限定行业。
        min_funds: 最少基金数。

    Returns:
        DataFrame[因子名, IC均值, IC标准差, ICIR, IC>0比例, 方向, 权重建议]。
    """
    universe_df = load_universe()
    if universe_df.empty:
        print("[ERROR] 无基金池数据")
        return pd.DataFrame()

    # 加载NAV
    nav_cache: dict[str, pd.Series] = {}
    for _, row in universe_df.iterrows():
        code = str(row["code6"])
        try:
            nav = load_nav_strict(code, return_basis=DEFAULT_RETURN_BASIS)
        except Exception as exc:
            print(f"nav_contract_rejected {code}: {exc}")
            continue
        if nav is not None:
            nav_cache[code] = nav
    print(f"基金池: {len(universe_df)} 只, 有NAV: {len(nav_cache)} 只")

    # 确定月份范围（最近N个月）
    all_dates: list[str] = []
    for nav in nav_cache.values():
        for dt in nav.index:
            all_dates.append(dt.strftime("%Y-%m"))
    if not all_dates:
        print("[ERROR] 无NAV数据")
        return pd.DataFrame()

    unique_months = sorted(set(all_dates))
    # 取最后 months_back 个月（去掉最后一个不完整的月）
    target_months = unique_months[-(months_back + 1):-1]
    if not target_months:
        target_months = unique_months[-months_back:]

    print(f"分析月份: {target_months}")
    if sector:
        print(f"限定行业: {sector}")

    # 逐月计算IC
    monthly_ics: dict[str, list[float]] = {}
    for month_str in target_months:
        ics = compute_ic_for_month(
            nav_cache,
            universe_df,
            month_str,
            sector,
            return_basis=DEFAULT_RETURN_BASIS,
        )
        if not ics:
            continue
        for fname, ic in ics.items():
            monthly_ics.setdefault(fname, []).append(ic)
        print(f"  {month_str}: {len(ics)} 因子, {sum(1 for v in ics.values() if v > 0)} 正IC")

    if not monthly_ics:
        print("[ERROR] 无有效IC数据")
        return pd.DataFrame()

    # 汇总
    rows = []
    for fname, ic_list in monthly_ics.items():
        ic_arr = np.array(ic_list)
        ic_mean = float(np.mean(ic_arr))
        ic_std = float(np.std(ic_arr))
        icir = ic_mean / ic_std if ic_std > 1e-8 else 0.0
        ic_positive_pct = float(np.mean(ic_arr > 0))
        direction = ALL_FACTOR_DIRECTION.get(fname, 1)

        # 权重建议：ICIR × 方向
        weight_suggest = icir * direction

        rows.append({
            "factor": fname,
            "ic_mean": round(ic_mean, 4),
            "ic_std": round(ic_std, 4),
            "icir": round(icir, 4),
            "ic_positive_pct": round(ic_positive_pct, 2),
            "direction": direction,
            "weight_suggest": round(weight_suggest, 4),
        })

    df = pd.DataFrame(rows)
    df = df.sort_values("icir", ascending=False, key=abs)
    return df


def print_sector_ic_summary(
    nav_cache: dict[str, pd.Series],
    universe_df: pd.DataFrame,
    months: list[str],
) -> None:
    """按行业输出IC摘要。"""
    sectors = list(FUND_SECTOR_KEYWORDS.keys())
    print("\n" + "=" * 70)
    print("  行业因子IC摘要")
    print("=" * 70)

    for sector in sectors:
        sector_ics: dict[str, list[float]] = {}
        for month_str in months:
            ics = compute_ic_for_month(
                nav_cache,
                universe_df,
                month_str,
                sector,
                return_basis=DEFAULT_RETURN_BASIS,
            )
            for fname, ic in ics.items():
                sector_ics.setdefault(fname, []).append(ic)

        if not sector_ics:
            continue

        # 找该行业最有预测力的因子
        top_factors = []
        for fname, ic_list in sector_ics.items():
            if len(ic_list) < 2:
                continue
            ic_mean = np.mean(ic_list)
            ic_std = np.std(ic_list)
            icir = ic_mean / ic_std if ic_std > 1e-8 else 0
            top_factors.append((fname, ic_mean, icir))

        top_factors.sort(key=lambda x: abs(x[2]), reverse=True)
        if top_factors:
            best = top_factors[0]
            print(f"\n  {sector}: Top因子={best[0]} (IC={best[1]:+.3f}, ICIR={best[2]:+.3f})")
            for fname, ic_mean, icir in top_factors[1:4]:
                print(f"         {fname}: IC={ic_mean:+.3f}, ICIR={icir:+.3f}")


def main() -> None:
    parser = argparse.ArgumentParser(description="因子IC分析")
    parser.add_argument("--months", type=int, default=6, help="回溯月数")
    parser.add_argument("--sector", type=str, default=None, help="限定行业")
    parser.add_argument("--top", type=int, default=20, help="显示Top因子数")
    parser.add_argument("--detail", action="store_true", help="显示行业IC摘要")
    args = parser.parse_args()

    df = run_ic_analysis(
        months_back=args.months,
        sector=args.sector,
    )

    if df.empty:
        return

    # 显示Top因子
    print(f"\n{'=' * 70}")
    print(f"  因子IC排名 (Top-{args.top})")
    print(f"{'=' * 70}")
    print(f"  {'因子':<25} {'IC均值':>8} {'ICIR':>8} {'IC>0%':>7} {'方向':>4} {'权重建议':>8}")
    print(f"  {'-' * 60}")

    for _, row in df.head(args.top).iterrows():
        print(f"  {row['factor']:<25} {row['ic_mean']:>+8.4f} {row['icir']:>+8.4f} "
              f"{row['ic_positive_pct']:>6.0%} {row['direction']:>+4d} {row['weight_suggest']:>+8.4f}")

    # 保存
    run_id, out_dir = versioned_research_output_dir(
        "factor_ic_analysis",
        root=DATA_DIR.parent / "results",
    )
    write_research_run_manifest(
        out_dir,
        build_research_run_manifest(
            run_id=run_id,
            return_basis=DEFAULT_RETURN_BASIS,
            input_paths=[
                Path(str(nav.attrs["source_path"]))
                for nav in nav_cache.values()
                if nav.attrs.get("source_path")
            ],
            sidecar_paths=[
                Path(str(nav.attrs["source_path"])).with_suffix(".metadata.json")
                for nav in nav_cache.values()
                if nav.attrs.get("source_path")
            ],
            exclusions={},
        ),
    )
    out_path = out_dir / "factor_ic.csv"
    df.to_csv(out_path, index=False)
    print(f"\n  保存: {out_path}")

    # 行业IC摘要
    if args.detail:
        universe_df = load_universe()
        nav_cache: dict[str, pd.Series] = {}
        for _, row in universe_df.iterrows():
            code = str(row["code6"])
            try:
                nav = load_nav_strict(code, return_basis=DEFAULT_RETURN_BASIS)
            except Exception:
                continue
            if nav is not None:
                nav_cache[code] = nav

        all_dates: list[str] = []
        for nav in nav_cache.values():
            for dt in nav.index:
                all_dates.append(dt.strftime("%Y-%m"))
        unique_months = sorted(set(all_dates))
        target_months = unique_months[-(args.months + 1):-1]
        if not target_months:
            target_months = unique_months[-args.months:]

        print_sector_ic_summary(nav_cache, universe_df, target_months)


if __name__ == "__main__":
    main()
