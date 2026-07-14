"""基准对比模块：做T vs 买入持有，红利基金 vs 板块平均。

所有函数显式声明类型，边界校验，异常捕获。
"""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass

import numpy as np
import pandas as pd

from core.metrics import (
    MetricsResult,
    NAV_DIR,
    load_nav_series,
    load_multi_nav,
    compute_portfolio_daily_returns,
    calc_metrics,
)

log = logging.getLogger(__name__)


# ── 数据结构 ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class BenchmarkResult:
    """单个策略的基准结果。"""
    name: str
    total_return: float
    annualized_return: float
    sharpe: float
    max_drawdown: float
    volatility: float
    win_rate: float
    trading_days: int


@dataclass(frozen=True)
class BenchmarkComparison:
    """基准对比结果。"""
    strategy_a: BenchmarkResult
    strategy_b: BenchmarkResult
    alpha: float          # A 相对 B 的超额收益
    sharpe_diff: float    # A - B 的 Sharpe 差异
    info_ratio: float     # 信息比率（如果日收益序列可用）


@dataclass(frozen=True)
class FullBenchmark:
    """完整基准报告。"""
    trading_vs_hold: BenchmarkComparison
    dividend_vs_sector: BenchmarkComparison
    details: dict[str, BenchmarkResult]


# ── 工具函数 ─────────────────────────────────────────────────────────────────


def _align_nav_series(
    nav_dict: dict[str, pd.Series],
    start: str,
    end: str,
) -> dict[str, pd.Series]:
    """对齐多只基金的NAV序列到相同日期范围。

    Args:
        nav_dict: {code: NAV Series}。
        start: 开始日期 YYYY-MM-DD。
        end: 结束日期 YYYY-MM-DD。

    Returns:
        对齐后的 {code: NAV Series}。
    """
    start_dt = pd.Timestamp(start)
    end_dt = pd.Timestamp(end)
    aligned: dict[str, pd.Series] = {}
    for code, s in nav_dict.items():
        mask = (s.index >= start_dt) & (s.index <= end_dt)
        sub = s[mask]
        if len(sub) >= 20:
            aligned[code] = sub
    return aligned


def _to_benchmark(m: MetricsResult) -> BenchmarkResult:
    """MetricsResult → BenchmarkResult。"""
    return BenchmarkResult(**m)


def _calc_comparison(
    rets_a: np.ndarray,
    rets_b: np.ndarray,
    name_a: str,
    name_b: str,
    trading_days: int,
) -> BenchmarkComparison:
    """计算两个策略的对比。

    Args:
        rets_a: 策略A日收益率。
        rets_b: 策略B日收益率。
        name_a: 策略A名称。
        name_b: 策略B名称。
        trading_days: 交易天数。

    Returns:
        BenchmarkComparison。
    """
    metric_a = _to_benchmark(calc_metrics(rets_a, name_a, trading_days))
    metric_b = _to_benchmark(calc_metrics(rets_b, name_b, trading_days))

    alpha = metric_a.total_return - metric_b.total_return
    sharpe_diff = metric_a.sharpe - metric_b.sharpe

    # 信息比率 = alpha 日均 / alpha 标准差
    min_len = min(len(rets_a), len(rets_b))
    if min_len > 10:
        diff = rets_a[:min_len] - rets_b[:min_len]
        info_ratio = float(np.mean(diff) / max(np.std(diff), 1e-8) * np.sqrt(252))
    else:
        info_ratio = 0.0

    return BenchmarkComparison(
        strategy_a=metric_a,
        strategy_b=metric_b,
        alpha=alpha,
        sharpe_diff=sharpe_diff,
        info_ratio=info_ratio,
    )


# ── 核心函数 ─────────────────────────────────────────────────────────────────


def buy_and_hold_return(
    fund_codes: list[str],
    date_range: tuple[str, str],
    initial_cash: float = 100000.0,
    name: str = "买入持有",
) -> BenchmarkResult:
    """等权买入持有基准。

    Args:
        fund_codes: 基金代码列表。
        date_range: (start_date, end_date)。
        initial_cash: 初始资金。

    Returns:
        BenchmarkResult。

    Raises:
        ValueError: 无有效基金数据。
    """
    if not fund_codes:
        raise ValueError("fund_codes 不能为空")

    nav_dict: dict[str, pd.Series] = {}
    for code in fund_codes:
        s = load_nav_series(code)
        if s is not None:
            nav_dict[code] = s

    if not nav_dict:
        raise ValueError(f"无有效NAV数据: {fund_codes}")

    aligned = _align_nav_series(nav_dict, date_range[0], date_range[1])
    if not aligned:
        raise ValueError(f"日期范围 {date_range} 内无足够数据")

    # 等权分配，计算每日组合收益率
    codes = list(aligned.keys())
    per_fund = initial_cash / len(codes)

    # 份额在基金首个可见NAV时才建立；此前的等权资金保持为现金。
    shares: dict[str, float] = {}
    for code in codes:
        shares[code] = 0.0

    # 合并所有日期
    all_dates = sorted(set().union(*(s.index for s in aligned.values())))

    daily_values: list[float] = []
    for dt in all_dates:
        total = 0.0
        for code in codes:
            s = aligned[code]
            mask = s.index <= dt
            if mask.any():
                nav = float(s[mask].iloc[-1])
                if shares[code] == 0.0 and nav > 0:
                    shares[code] = per_fund / nav
                total += shares[code] * nav if shares[code] else per_fund
            else:
                total += per_fund
        daily_values.append(total)

    if len(daily_values) < 2:
        raise ValueError("计算出的交易日不足 2 天")

    daily_rets = np.array([
        daily_values[i] / daily_values[i - 1] - 1.0
        for i in range(1, len(daily_values))
    ])

    return _to_benchmark(calc_metrics(daily_rets, name, len(all_dates)))


def sample_universe_returns(
    n_samples: int,
    date_range: tuple[str, str],
    min_nav_days: int = 120,
    seed: int = 42,
) -> BenchmarkResult:
    """从全市场随机抽样N只基金的等权组合收益（板块平均代理）。

    Args:
        n_samples: 抽样数量。
        date_range: (start_date, end_date)。
        min_nav_days: 最少NAV天数。
        seed: 随机种子。

    Returns:
        BenchmarkResult（板块平均）。

    Raises:
        ValueError: 可用基金不足。
    """
    if n_samples < 1:
        raise ValueError(f"n_samples 必须 >= 1: {n_samples}")

    all_codes = [
        f.stem for f in NAV_DIR.glob("*.csv")
    ]
    if len(all_codes) < n_samples:
        raise ValueError(f"可用基金 {len(all_codes)} < 请求 {n_samples}")

    rng = random.Random(seed)

    # 过滤数据充足的基金
    eligible: list[str] = []
    for _ in range(min(n_samples * 3, len(all_codes))):
        code = rng.choice(all_codes)
        s = load_nav_series(code)
        if s is not None and len(s) >= min_nav_days:
            eligible.append(code)
            if len(eligible) >= n_samples:
                break

    if len(eligible) < max(3, n_samples // 2):
        raise ValueError(f"符合条件的基金不足: {len(eligible)}/{n_samples}")

    log.info("板块平均: 抽样 %d 只基金", len(eligible))
    return buy_and_hold_return(eligible, date_range, name="板块平均")


def compare_trading_vs_hold(
    fund_codes: list[str],
    date_range: tuple[str, str],
    trading_results: "list[DayResult] | None" = None,
    initial_cash: float = 100000.0,
) -> BenchmarkComparison:
    """做T vs 买入持有对比。

    Args:
        fund_codes: 基金代码列表。
        date_range: (start_date, end_date)。
        trading_results: 已有的做T结果（DayResult列表）。为None则只返回持有基准。
        initial_cash: 初始资金。

    Returns:
        BenchmarkComparison。
    """
    # 买入持有
    hold = buy_and_hold_return(fund_codes, date_range, initial_cash, name="买入持有")

    if trading_results is None:
        # 没有做T结果，返回一个空对比
        empty = BenchmarkResult(
            name="做T", total_return=0.0, annualized_return=0.0,
            sharpe=0.0, max_drawdown=0.0, volatility=0.0,
            win_rate=0.0, trading_days=0,
        )
        return BenchmarkComparison(
            strategy_a=empty, strategy_b=hold,
            alpha=0.0, sharpe_diff=0.0, info_ratio=0.0,
        )

    # 从 DayResult 提取日收益率
    daily_rets = np.array([r.daily_return for r in trading_results])
    trading = _to_benchmark(calc_metrics(daily_rets, "做T", len(trading_results)))

    return BenchmarkComparison(
        strategy_a=trading, strategy_b=hold,
        alpha=trading.total_return - hold.total_return,
        sharpe_diff=trading.sharpe - hold.sharpe,
        info_ratio=0.0,
    )


def run_full_benchmark(
    dividend_funds: list[str],
    sector_sample_size: int,
    date_range: tuple[str, str],
    trading_results: "list[DayResult] | None" = None,
    initial_cash: float = 100000.0,
) -> FullBenchmark:
    """运行完整基准对比：做T vs 持有 + 红利 vs 板块平均。

    Args:
        dividend_funds: 红利基金代码列表。
        sector_sample_size: 板块平均抽样数量。
        date_range: (start_date, end_date)。
        trading_results: 做T结果。
        initial_cash: 初始资金。

    Returns:
        FullBenchmark。
    """
    # 1. 做T vs 买入持有
    tvh = compare_trading_vs_hold(
        dividend_funds, date_range, trading_results, initial_cash,
    )

    # 2. 红利基金 vs 板块平均
    div_hold = buy_and_hold_return(dividend_funds, date_range, initial_cash, name="红利基金")
    sector = sample_universe_returns(sector_sample_size, date_range, seed=42)

    div_rets = _compute_daily_returns_from_nav(dividend_funds, date_range)
    sector_rets = _compute_daily_returns_from_nav_sample(
        sector_sample_size, date_range, seed=42,
    )

    min_len = min(len(div_rets), len(sector_rets))
    if min_len > 10:
        diff = div_rets[:min_len] - sector_rets[:min_len]
        ir = float(np.mean(diff) / max(np.std(diff), 1e-8) * np.sqrt(252))
    else:
        ir = 0.0

    dvs = BenchmarkComparison(
        strategy_a=div_hold, strategy_b=sector,
        alpha=div_hold.total_return - sector.total_return,
        sharpe_diff=div_hold.sharpe - sector.sharpe,
        info_ratio=ir,
    )

    details: dict[str, BenchmarkResult] = {
        "做T": tvh.strategy_a,
        "红利持有": div_hold,
        "板块平均": sector,
    }

    return FullBenchmark(
        trading_vs_hold=tvh,
        dividend_vs_sector=dvs,
        details=details,
    )


def _compute_daily_returns_from_nav(
    fund_codes: list[str],
    date_range: tuple[str, str],
) -> np.ndarray:
    """等权组合日收益率（委托 metrics 模块）。"""
    nav_dict = load_multi_nav(fund_codes)
    return compute_portfolio_daily_returns(fund_codes, nav_dict, date_range[0], date_range[1])


def _compute_daily_returns_from_nav_sample(
    n_samples: int,
    date_range: tuple[str, str],
    seed: int = 42,
) -> np.ndarray:
    """板块平均日收益率（随机抽样等权组合）。"""
    all_codes = [f.stem for f in NAV_DIR.glob("*.csv")]
    rng = random.Random(seed)
    eligible: list[str] = []
    for _ in range(min(n_samples * 3, len(all_codes))):
        code = rng.choice(all_codes)
        s = load_nav_series(code)
        if s is not None and len(s) >= 120:
            eligible.append(code)
            if len(eligible) >= n_samples:
                break
    return _compute_daily_returns_from_nav(eligible, date_range)


# ── 报告 ─────────────────────────────────────────────────────────────────────


def print_benchmark_report(bench: FullBenchmark) -> None:
    """打印基准对比报告。"""
    print()
    print("=" * 70)
    print("  基准对比报告")
    print("=" * 70)

    # 做T vs 持有
    tvh = bench.trading_vs_hold
    print()
    print("  ── 做T vs 买入持有 ──")
    print(f"  {'策略':<10} {'收益':>8} {'年化':>8} {'Sharpe':>8} {'回撤':>8} {'波动率':>8} {'胜率':>6}")
    print(f"  {'-' * 62}")
    _print_row(tvh.strategy_a)
    _print_row(tvh.strategy_b)
    print(f"  {'Alpha':<10} {tvh.alpha:>+7.2%} {'':>8} {tvh.sharpe_diff:>+7.2f}")

    # 红利 vs 板块
    dvs = bench.dividend_vs_sector
    print()
    print("  ── 红利基金 vs 板块平均 ──")
    print(f"  {'策略':<10} {'收益':>8} {'年化':>8} {'Sharpe':>8} {'回撤':>8} {'波动率':>8} {'胜率':>6}")
    print(f"  {'-' * 62}")
    _print_row(dvs.strategy_a)
    _print_row(dvs.strategy_b)
    print(f"  {'Alpha':<10} {dvs.alpha:>+7.2%} {'':>8} {dvs.sharpe_diff:>+7.2f}")
    print(f"  {'信息比率':<10} {dvs.info_ratio:>+7.2f}")

    print()
    print("=" * 70)


def _print_row(r: BenchmarkResult) -> None:
    """打印一行基准数据。"""
    print(
        f"  {r.name:<10} {r.total_return:>+7.2%} {r.annualized_return:>+7.2%} "
        f"{r.sharpe:>+7.2f} {r.max_drawdown:>+7.2%} {r.volatility:>7.2%} {r.win_rate:>5.0%}"
    )
