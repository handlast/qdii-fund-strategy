"""政策池历史回测：动态池 vs 静态池超额收益（增强版）。

逻辑：
1. 从 data/factor/daily/*.json 读取历史政策信号
2. 从 data/factor/daily/sector_density/ 读取行业密度信号
3. 从 data/factor/daily/report_momentum/ 读取评级动量信号
4. 每月根据政策+行业信号确定活跃行业 → 动态池
5. 用NAV因子对基金质量打分，质量加权
6. 对比动态池 vs 静态池的下月收益
7. 输出超额收益统计

用法：
    python scripts/policy_pool_backtest.py
    python scripts/policy_pool_backtest.py --min-months 3 --top-pct 0.5
"""

from __future__ import annotations

import io
import json
import sys
import warnings
from datetime import date
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
warnings.filterwarnings("ignore")

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from scripts._backtest_common import (
    DEFAULT_RETURN_BASIS,
    QDII_KEYWORDS, FUND_SECTOR_KEYWORDS,
    load_universe, load_nav_strict, classify_fund_sector, get_monthly_return,
    month_end, compute_quality_score_raw, compute_quality_scores_normalized,
    build_research_run_manifest,
    versioned_research_output_dir,
    write_research_run_manifest,
)

DAILY_FACTOR_DIR = DATA_DIR / "factor" / "daily"
MONTHLY_FACTOR_DIR = DATA_DIR / "factor" / "monthly"
NAV_DIR = DATA_DIR / "historical" / "nav"
UNIVERSE_FILE = DATA_DIR / "historical" / "funds_universe.csv"
MONTHLY_POLICY_FILE = MONTHLY_FACTOR_DIR / "policy_factors_monthly.csv"

# Legacy alias
POLICY_DIR = DAILY_FACTOR_DIR

SECTOR_DENSITY_DIR = DATA_DIR / "factor" / "daily" / "sector_density"
REPORT_MOMENTUM_DIR = DATA_DIR / "factor" / "daily" / "report_momentum"
LEGACY_REPORT_SOURCE = "研报聚合"


def load_sector_density_signals(month_str: str) -> dict[str, float]:
    """加载某月的行业密度信号（heat_7d均值作为行业热度）。

    Args:
        month_str: YYYY-MM格式月份。

    Returns:
        {行业: heat_7d均值} 字典。
    """
    result: dict[str, float] = {}
    if not SECTOR_DENSITY_DIR.exists():
        return result

    # 收集该月所有天的行业密度数据
    by_sector: dict[str, list[float]] = {}
    for f in sorted(SECTOR_DENSITY_DIR.glob(f"{month_str[:4]}-{month_str[5:]}*.json")):
        try:
            data = json.loads(f.read_text("utf-8"))
            for sec in data.get("sectors", []):
                sector = sec.get("sector", "")
                heat = sec.get("heat_7d", 0)
                if sector and heat > 0:
                    by_sector.setdefault(sector, []).append(float(heat))
        except Exception:
            pass

    # 取均值
    for sector, vals in by_sector.items():
        if vals:
            result[sector] = float(np.mean(vals))
    return result


def load_rating_momentum_signals(month_str: str) -> dict[str, int]:
    """加载某月的评级动量信号。

    Args:
        month_str: YYYY-MM格式月份。

    Returns:
        {股票代码: 评级升级次数} 字典。
    """
    result: dict[str, int] = {}
    if not REPORT_MOMENTUM_DIR.exists():
        return result

    for f in sorted(REPORT_MOMENTUM_DIR.glob(f"{month_str[:4]}-{month_str[5:]}*.json")):
        try:
            data = json.loads(f.read_text("utf-8"))
            upgrades = data.get("rating_upgrades", 0)
            downgrades = data.get("rating_downgrades", 0)
            # 净升级次数
            net = int(upgrades) - int(downgrades)
            if net > 0:
                # 动量信号：有净升级的行业
                result[f.stem] = net
        except Exception:
            pass
    return result


def get_enhanced_active_sectors(
    month_str: str,
    policy_sectors: list[str],
    density_threshold: float = 0.05,
) -> list[str]:
    """增强活跃行业判断：政策信号 + 行业密度 + 评级动量。

    Args:
        month_str: YYYY-MM格式月份。
        policy_sectors: 政策信号识别的行业。
        density_threshold: 行业密度阈值（heat_7d > 此值才纳入）。

    Returns:
        增强后的活跃行业列表。
    """
    enhanced: set[str] = set(policy_sectors)

    # 行业密度信号
    density = load_sector_density_signals(month_str)
    for sector, heat in density.items():
        if heat >= density_threshold:
            # 中文行业名映射
            for cn_name, keywords in FUND_SECTOR_KEYWORDS.items():
                if sector in keywords or sector == cn_name:
                    enhanced.add(cn_name)
                    break

    return sorted(enhanced)


def get_active_sectors_from_monthly(month_str: str) -> list[str]:
    """从月度政策因子提取活跃行业（28天滚动窗口）。"""
    monthly_dir = MONTHLY_FACTOR_DIR
    if not monthly_dir.exists():
        return []

    # 找该月最后一天的JSON
    month_files = sorted(monthly_dir.glob(f"{month_str[:7]}-*.json"))
    if not month_files:
        return []

    # 取最后一天的数据
    last_file = month_files[-1]
    try:
        data = json.loads(last_file.read_text("utf-8"))
        sectors_str = data.get("active_sectors", "")
        if sectors_str:
            return sectors_str.split("|")
    except Exception:
        pass

    # fallback: 从daily factor提取行业
    policy_files = sorted(DAILY_FACTOR_DIR.glob(f"{month_str[:4]}-{month_str[5:]}*.json"))
    if not policy_files:
        return []
    sectors: set[str] = set()
    for f in policy_files:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            for item in data.get("items", []):
                if item.get("source") == LEGACY_REPORT_SOURCE:
                    continue
                cls = item.get("classification", "")
                if cls in ("confirmed_real", "likely_real"):
                    sectors.update(item.get("sectors", []))
        except Exception:
            pass
    return sorted(sectors)


def build_dynamic_pool_for_month(
    universe: pd.DataFrame,
    active_sectors: list[str],
    quality_scores: dict[str, float] | None = None,
    top_pct: float = 1.0,
) -> list[str]:
    """为指定月份构建动态池（增强版：质量筛选）。

    Args:
        universe: 基金universe DataFrame。
        active_sectors: 活跃行业列表。
        quality_scores: {code6: quality_score} 质量评分，None=不过滤。
        top_pct: 质量筛选百分位（0.5=只保留质量分前50%）。

    Returns:
        动态池基金代码列表。
    """
    if not active_sectors:
        candidates = universe[
            ~universe["name"].str.contains("|".join(QDII_KEYWORDS), na=False)
        ]["code6"].tolist()
    else:
        candidates = []
        for _, row in universe.iterrows():
            name = str(row["name"])
            code = str(row["code6"])
            if any(kw in name for kw in QDII_KEYWORDS):
                continue
            sector = classify_fund_sector(name)
            if sector in active_sectors:
                candidates.append(code)

    # 质量筛选
    if quality_scores and candidates and top_pct < 1.0:
        scored = [(c, quality_scores.get(c, -1.0)) for c in candidates]
        scored.sort(key=lambda x: x[1], reverse=True)
        cutoff = max(1, int(len(scored) * top_pct))
        candidates = [c for c, _ in scored[:cutoff]]

    return candidates


def run_backtest(
    min_months: int = 1,
    top_pct: float = 1.0,
    cost_bps: float = 20.0,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> None:
    """运行政策池回测（增强版）。

    Args:
        min_months: 最少月数才输出结果。
        top_pct: 质量筛选百分位（0.5=只保留前50%质量分的基金）。
        cost_bps: 每次换仓的单边交易成本（基点），默认20bps=0.2%。
    """
    universe = load_universe()
    if universe.empty:
        print("[ERROR] 无基金池数据")
        return

    # 加载所有NAV
    nav_cache: dict[str, pd.Series] = {}
    nav_rejections: dict[str, dict[str, object]] = {}
    for _, row in universe.iterrows():
        code = str(row["code6"])
        try:
            nav = load_nav_strict(code, return_basis=return_basis)
        except Exception as exc:
            print(f"nav_contract_rejected {code}: {exc}")
            nav_rejections[code] = {
                "status": "nav_contract_rejected",
                "code": code,
                "reason": str(exc),
            }
            continue
        if nav is not None:
            nav_cache[code] = nav
    print(f"基金池: {len(universe)} 只, 有NAV: {len(nav_cache)} 只")

    # 从policy JSON提取月度信号
    policy_months: dict[str, list[str]] = {}  # month_str -> active_sectors
    for f in sorted(POLICY_DIR.glob("*.json")):
        if f.name == "dynamic_pool.json":
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            dt = data.get("date", f.stem)
            month_str = dt[:7]  # YYYY-MM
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

    # 去重
    for k in policy_months:
        policy_months[k] = sorted(set(policy_months[k]))

    if not policy_months:
        print("[WARN] 无政策信号数据，无法回测")
        print("  需要先运行 python tools/policy_mine.py 积累数据")
        return

    print(f"政策信号月份: {len(policy_months)}")
    for m, s in sorted(policy_months.items()):
        print(f"  {m}: {s or '无（全池）'}")

    # 回测：每月对比动态池 vs 静态池
    static_pool = universe[
        ~universe["name"].str.contains("|".join(QDII_KEYWORDS), na=False)
    ]["code6"].tolist()

    cost_rate = cost_bps / 10000  # 基点转比例
    results = []
    prev_dynamic_set: set[str] = set()

    for month_str, policy_sectors in sorted(policy_months.items()):
        year, month = int(month_str[:4]), int(month_str[5:7])

        # 增强活跃行业：政策 + 行业密度
        active_sectors = get_enhanced_active_sectors(month_str, policy_sectors)

        # 计算质量评分（百分位归一化）
        signal_end = month_end(year, month)
        all_codes = list(nav_cache.keys())
        quality_scores = compute_quality_scores_normalized(nav_cache, all_codes, signal_end)

        # 动态池（带质量筛选）
        dynamic_pool = build_dynamic_pool_for_month(universe, active_sectors, quality_scores, top_pct)
        if not dynamic_pool:
            continue

        # 计算下月收益（信号月的下一个月）
        next_month = month + 1
        next_year = year
        if next_month > 12:
            next_month = 1
            next_year += 1

        dynamic_returns: list[float] = []
        static_returns: list[float] = []
        dynamic_quality_avg = 0.0
        for code in dynamic_pool:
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
                dynamic_returns.append(ret)
                dynamic_quality_avg += quality_scores.get(code, 0)
        if dynamic_returns:
            dynamic_quality_avg /= len(dynamic_returns)

        for code in static_pool:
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
                static_returns.append(ret)

        if not dynamic_returns or not static_returns:
            continue

        # 交易成本：计算换仓比例
        current_set = set(dynamic_pool)
        new_buys = current_set - prev_dynamic_set
        sells = prev_dynamic_set - current_set
        n_trades = len(new_buys) + len(sells)
        turnover = n_trades / max(len(current_set), 1)
        trade_cost_pct = turnover * cost_rate * 100  # 百分比单位

        dynamic_avg = np.mean(dynamic_returns) * 100 - trade_cost_pct  # 统一为百分比
        static_avg = np.mean(static_returns) * 100
        alpha = dynamic_avg - static_avg

        prev_dynamic_set = current_set

        results.append({
            "signal_month": month_str,
            "return_month": f"{next_year}-{next_month:02d}",
            "active_sectors": ", ".join(active_sectors) or "全池",
            "policy_sectors": ", ".join(policy_sectors) or "无",
            "dynamic_count": len(dynamic_returns),
            "static_count": len(static_returns),
            "dynamic_return": round(dynamic_avg, 2),
            "static_return": round(static_avg, 2),
            "alpha": round(alpha, 2),
            "quality_avg": round(dynamic_quality_avg, 3),
            "turnover": round(turnover, 2),
            "trade_cost": round(trade_cost_pct, 3),
        })

    if not results:
        print("[WARN] 无足够数据计算收益（需要信号月的下月NAV数据）")
        return

    # 输出结果
    print(f"\n{'='*100}")
    print(f"  政策池回测：动态池 vs 静态池（增强版）")
    print(f"{'='*100}")
    print(f"\n  {'信号月':<10s} {'收益月':<10s} {'活跃行业':<25s} {'动态池':>6s} {'静态池':>6s} {'超额':>6s} {'换手':>5s} {'成本':>5s}")
    print(f"  {'-'*95}")

    for r in results:
        print(f"  {r['signal_month']:<10s} {r['return_month']:<10s} {r['active_sectors']:<25s} "
              f"{r['dynamic_return']:>+5.1f}% {r['static_return']:>+5.1f}% {r['alpha']:>+5.1f}% "
              f"{r['turnover']:>4.0%} {r['trade_cost']:>4.2f}%")

    # 汇总
    alphas = [r["alpha"] for r in results]
    print(f"\n  汇总:")
    print(f"    月数: {len(results)}")
    print(f"    平均超额: {np.mean(alphas):+.2f}%")
    print(f"    超额>0占比: {sum(1 for a in alphas if a > 0)/len(alphas):.0%}")
    print(f"    最大超额: {max(alphas):+.2f}%")
    print(f"    最小超额: {min(alphas):+.2f}%")
    print(f"    质量筛选: top {top_pct:.0%}")

    # 政策 vs 增强对比
    policy_only = [r for r in results if r["active_sectors"] != r.get("policy_sectors", r["active_sectors"])]
    if policy_only:
        enhanced_alphas = [r["alpha"] for r in policy_only]
        print(f"\n  增强信号贡献（行业密度/评级动量额外覆盖的月份）:")
        print(f"    月数: {len(policy_only)}")
        print(f"    平均超额: {np.mean(enhanced_alphas):+.2f}%")

    if len(results) >= min_months:
        # 保存结果
        input_paths = [
            Path(str(nav.attrs["source_path"]))
            for nav in nav_cache.values()
            if nav.attrs.get("source_path")
        ]
        run_id, out_dir = versioned_research_output_dir("policy_pool_backtest")
        out_file = out_dir / "policy_pool_backtest.csv"
        manifest = build_research_run_manifest(
            run_id=run_id,
            return_basis=return_basis,
            input_paths=input_paths,
            sidecar_paths=[path.with_suffix(".metadata.json") for path in input_paths],
            fee_bps=cost_bps,
            exclusions=nav_rejections,
        )
        write_research_run_manifest(out_dir, manifest)
        pd.DataFrame(results).to_csv(out_file, index=False)
        print(f"\n  保存: {out_file}")


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="政策池回测（增强版）")
    parser.add_argument("--min-months", type=int, default=1, help="最少月数")
    parser.add_argument("--top-pct", type=float, default=1.0, help="质量筛选百分位(0.5=前50%%)")
    parser.add_argument("--cost-bps", type=float, default=20.0, help="交易成本(基点, 20=0.2%%)")
    args = parser.parse_args()
    run_backtest(args.min_months, args.top_pct, args.cost_bps)


if __name__ == "__main__":
    main()
