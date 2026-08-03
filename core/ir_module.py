"""IR 模块：Grinold 基本定律 IR = TC × IC × √BR 的完整实现。

Grinold, R. (1989), "The Fundamental Law of Active Management"
Grinold & Kahn, "Active Portfolio Management" (2nd ed.)

IR  = TC × IC × √BR
BR  = B × T
  B = 每次决策的独立资产数（去相关后的持仓有效数）
  T = 每年独立决策次数（去自相关后的换仓次数）

月度选基场景：
  IR_annual = IC_monthly × √(B_eff × 12) × TC
  其中 B_eff = 月均有效持仓 × 时间独立性
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np
import pandas as pd

log = logging.getLogger(__name__)


# ── 数据结构 ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class IRDecomposition:
    """IR 分解结果（不可变）。"""
    ic: float                  # 月均 Rank IC
    ic_annual: float           # 年化 IC = ic × √12
    b_effective: float         # 有效独立资产数（月均 1/HHI）
    t_independent: float       # 年独立决策次数（12 × 时间独立性）
    br: float                  # 广度 = B × T
    tc: float                  # 转化系数（信号→持仓效率，0~1）
    ir: float                  # 月 IR = TC × IC × √(B × τ)
    ir_annual: float           # 年 IR = TC × IC × √BR
    n_total_bets: int          # 总下注次数（原始）
    n_independent_bets: float  # 独立下注次数 = BR
    monthly_ic: list[float]    # 每月 IC 值序列


@dataclass(frozen=True)
class MonthlyBet:
    """单月下注记录（不可变）。"""
    month: str                 # YYYY-MM
    holdings: frozenset[str]   # 持仓基金代码
    weights: tuple[float, ...] # 每只基金权重（与 holdings 顺序无关）
    predicted: tuple[float, ...]  # 因子预测值
    actual: tuple[float, ...]     # 实际收益
    turnover: float            # 与上月的换手率（0~1）


# ── 内部工具 ─────────────────────────────────────────────────────────────────


def _safe_rank_corrcoef(
    x: tuple[float, ...] | list[float],
    y: tuple[float, ...] | list[float],
) -> float:
    """Spearman rank 相关系数，带完整边界校验。

    Args:
        x: 第一组数值。
        y: 第二组数值。

    Returns:
        Spearman ρ。以下情况返回 0.0：
        - 长度不一致
        - 有效样本 < 5
        - 任一序列方差为 0（全相同值）
    """
    if len(x) != len(y):
        log.warning("_safe_rank_corrcoef: 长度不一致 %d vs %d", len(x), len(y))
        return 0.0
    if len(x) < 5:
        return 0.0

    rx = pd.Series(x).rank().values
    ry = pd.Series(y).rank().values

    std_x = float(np.std(rx))
    std_y = float(np.std(ry))
    if std_x < 1e-10 or std_y < 1e-10:
        return 0.0

    return float(np.corrcoef(rx, ry)[0, 1])


# ── 核心计算 ─────────────────────────────────────────────────────────────────


def rank_ic(predicted: tuple[float, ...], actual: tuple[float, ...]) -> float:
    """Spearman Rank IC。

    Args:
        predicted: 因子预测值。
        actual: 实际收益。

    Returns:
        Rank IC 值。样本 < 5 或方差为 0 时返回 0.0。
    """
    return _safe_rank_corrcoef(predicted, actual)


def effective_n_hhi(weights: tuple[float, ...] | list[float]) -> float:
    """有效持仓数 = 1 / Σ(w_i²)，HHI 倒数。

    等权 K 只时返回 K。集中持有时 < K。

    Args:
        weights: 持仓权重（自动归一化，允许不等权）。

    Returns:
        有效持仓数 ≥ 1.0。空列表返回 0.0。负权重视为无效，返回 0.0。
    """
    if not weights:
        return 0.0
    w = np.array(weights, dtype=float)
    if np.any(w < 0):
        log.warning("effective_n_hhi: 存在负权重，返回 0.0")
        return 0.0
    total = w.sum()
    if total < 1e-10:
        return 0.0
    w = w / total
    hhi = float(np.sum(w ** 2))
    return 1.0 / max(hhi, 1e-10)


def temporal_independence(holdings_sequence: list[frozenset[str]]) -> float:
    """时间独立性系数 = 1 - 平均月间持仓重叠度（Jaccard 距离）。

    Args:
        holdings_sequence: 按时间顺序的持仓集合列表。

    Returns:
        0~1 之间的值。
        1.0 = 每月完全不同持仓（完全独立）。
        0.0 = 每月完全相同持仓（完全相关）。
        只有 1 个月数据时返回 1.0。
    """
    if len(holdings_sequence) < 2:
        return 1.0

    overlaps: list[float] = []
    for i in range(1, len(holdings_sequence)):
        prev = holdings_sequence[i - 1]
        curr = holdings_sequence[i]
        if not prev or not curr:
            continue
        intersection = len(prev & curr)
        union = len(prev | curr)
        if union > 0:
            overlaps.append(intersection / union)

    if not overlaps:
        return 1.0
    return 1.0 - float(np.mean(overlaps))


def compute_tc(bets: list[MonthlyBet]) -> float:
    """转化系数 TC（Transfer Coefficient）。

    TC 衡量因子信号转化为持仓权重的效率：
    - TC = 1.0：按因子排名严格分配权重（无约束）
    - TC < 1.0：受行业约束、流动性、等权重策略等影响
    - TC = 0.0：权重与因子完全无关

    等权持仓时：因子排名与等权无差异 → TC = 0.0（信号未被利用）。
    这是正确行为：等权策略不利用因子信息，TC 应为 0。

    计算方式：每月 Rank_IC(预测值, 权重)，取均值后 clip 到 [0, 1]。

    Args:
        bets: 月下注记录列表。

    Returns:
        TC 值 ∈ [0, 1]。无有效数据返回 0.0。
    """
    if not bets:
        return 0.0

    tc_values: list[float] = []
    for bet in bets:
        if len(bet.predicted) < 5 or len(bet.weights) < 5:
            continue
        tc = _safe_rank_corrcoef(bet.predicted, bet.weights)
        tc_values.append(tc)

    if not tc_values:
        return 0.0

    raw_tc = float(np.mean(tc_values))
    return float(np.clip(raw_tc, 0.0, 1.0))


# ── IR 分解 ──────────────────────────────────────────────────────────────────


def decompose_ir(bets: list[MonthlyBet]) -> IRDecomposition:
    """完整 IR 分解：IR = TC × IC × √BR。

    Args:
        bets: 按时间顺序的月下注记录（至少 1 条）。

    Returns:
        IRDecomposition 包含所有分解分量。
        空输入返回全零结果。
    """
    if not bets:
        return IRDecomposition(
            ic=0.0, ic_annual=0.0, b_effective=0.0, t_independent=0.0,
            br=0.0, tc=0.0, ir=0.0, ir_annual=0.0,
            n_total_bets=0, n_independent_bets=0.0, monthly_ic=[],
        )

    # 1. IC：每月 Rank IC
    monthly_ics: list[float] = [rank_ic(b.predicted, b.actual) for b in bets]
    ic_monthly = float(np.mean(monthly_ics))

    # 2. B（有效独立资产数）：月均 1/HHI
    monthly_eff_n: list[float] = [
        effective_n_hhi(b.weights) for b in bets if b.weights
    ]
    b_effective = float(np.mean(monthly_eff_n)) if monthly_eff_n else 0.0

    # 3. T（年独立决策次数）：12 × 时间独立性
    holdings_seq = [b.holdings for b in bets]
    temp_ind = temporal_independence(holdings_seq)
    t_independent = 12.0 * temp_ind

    # 4. BR = B × T
    br = b_effective * t_independent

    # 5. TC
    tc = compute_tc(bets)

    # 6. IR
    #    月 IR：IC 是月度的，N 取单月独立下注数 = B × τ
    #    τ = 时间独立性（月间去相关系数）
    ir_monthly = tc * ic_monthly * np.sqrt(b_effective * temp_ind)
    ir_annual = tc * ic_monthly * np.sqrt(br)

    # 7. 独立下注次数
    n_total = sum(len(b.holdings) for b in bets)
    n_independent = br

    return IRDecomposition(
        ic=round(ic_monthly, 4),
        ic_annual=round(ic_monthly * np.sqrt(12), 4),
        b_effective=round(b_effective, 2),
        t_independent=round(t_independent, 2),
        br=round(br, 2),
        tc=round(tc, 4),
        ir=round(ir_monthly, 4),
        ir_annual=round(ir_annual, 4),
        n_total_bets=n_total,
        n_independent_bets=round(n_independent, 2),
        monthly_ic=[round(x, 4) for x in monthly_ics],
    )


def print_ir_report(decomp: IRDecomposition, label: str = "") -> None:
    """打印 IR 分解报告。

    Args:
        decomp: IR 分解结果。
        label: 可选标签。
    """
    sqrt_br = np.sqrt(max(decomp.br, 0.0))
    print()
    print("=" * 60)
    if label:
        print(f"  IR 分解: {label}")
    else:
        print("  IR 分解")
    print("=" * 60)
    print(f"  IC (月均)       = {decomp.ic:+.4f}")
    print(f"  IC (年化)       = {decomp.ic_annual:+.4f}  (IC × √12)")
    print(f"  B  (有效持仓)   = {decomp.b_effective:.2f}  (1/HHI 月均)")
    print(f"  T  (年决策次数) = {decomp.t_independent:.2f}  (12 × 时间独立性)")
    print(f"  BR (广度)       = {decomp.br:.2f}  (B × T)")
    print(f"  √BR             = {sqrt_br:.2f}")
    print(f"  TC (转化系数)   = {decomp.tc:.4f}  (信号→持仓效率)")
    print(f"  IR (月)         = {decomp.ir:+.4f}  (TC × IC × √(B×τ))")
    print(f"  IR (年)         = {decomp.ir_annual:+.4f}  (TC × IC × √BR)")
    print(f"  总下注次数      = {decomp.n_total_bets}")
    print(f"  独立下注次数    = {decomp.n_independent_bets:.1f}  (= BR)")
    print()
    print(f"  月度IC序列: {[f'{x:+.3f}' for x in decomp.monthly_ic]}")
    print("=" * 60)


# ── 快捷接口 ─────────────────────────────────────────────────────────────────


def compute_ir_from_backtest(
    months: list[str],
    monthly_holdings: list[set[str]],
    monthly_weights: list[list[float]],
    monthly_predicted: list[list[float]],
    monthly_actual: list[list[float]],
    monthly_turnover: list[float] | None = None,
) -> IRDecomposition:
    """从回测数据直接计算 IR。

    Args:
        months: 月份列表 ["YYYY-MM", ...]。
        monthly_holdings: 每月持仓代码集合。
        monthly_weights: 每月持仓权重。
        monthly_predicted: 每月因子预测值。
        monthly_actual: 每月实际收益。
        monthly_turnover: 每月换手率（可选，默认全 0）。

    Returns:
        IRDecomposition。

    Raises:
        ValueError: 输入列表长度不一致。
    """
    n = len(months)
    lists = [monthly_holdings, monthly_weights, monthly_predicted, monthly_actual]
    names = ["monthly_holdings", "monthly_weights", "monthly_predicted", "monthly_actual"]

    for lst, name in zip(lists, names):
        if len(lst) != n:
            raise ValueError(
                f"compute_ir_from_backtest: {name} 长度 {len(lst)} "
                f"与 months 长度 {n} 不一致"
            )

    if monthly_turnover is None:
        monthly_turnover = [0.0] * n
    elif len(monthly_turnover) != n:
        raise ValueError(
            f"compute_ir_from_backtest: monthly_turnover 长度 "
            f"{len(monthly_turnover)} 与 months 长度 {n} 不一致"
        )

    bets = [
        MonthlyBet(
            month=months[i],
            holdings=frozenset(monthly_holdings[i]),
            weights=tuple(monthly_weights[i]),
            predicted=tuple(monthly_predicted[i]),
            actual=tuple(monthly_actual[i]),
            turnover=monthly_turnover[i],
        )
        for i in range(n)
    ]
    return decompose_ir(bets)
