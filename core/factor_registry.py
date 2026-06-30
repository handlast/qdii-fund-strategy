"""统一因子注册表：汇总9个来源的全部因子，供回测/IC测试/组合优化使用。

来源：
    1. nav (30)         — core/factor_utils.compute_nav_factors
    2. custom (8)       — scripts/custom_factors.CUSTOM_FACTORS
    3. static (11)      — 雪球+经理因子
    4. policy (5)       — LLM政策评分
    5. heat (11)        — 研报热力因子
    6. sector (14)      — 行业密度因子
    7. momentum (6)     — 评级动量因子
    8. market (13)      — 市场行情因子
    9. tsfresh (392)    — 自动挖掘因子

用法：
    from core.factor_registry import get_registry, FactorDef
    reg = get_registry()
    for name, fdef in reg.items():
        print(name, fdef.direction, fdef.source)
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from core.config import DATA_DIR

log = logging.getLogger(__name__)

# ── 因子定义 ──────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class FactorDef:
    """单个因子的元数据。"""
    name: str               # 唯一标识（如 "sharpe", "policy.policy_total_score"）
    source: str             # 来源：nav/custom/static/policy/heat/sector/momentum/market/tsfresh
    direction: int          # 1=正向(越大越好), -1=反向(越小越好)
    computation: str        # 人类可读的计算说明
    category: str = ""      # 分类标签：risk/return/momentum/policy/report/market/tsfresh
    mean_ic: float = 0.0    # 历史IC均值（如有）
    icir: float = 0.0       # IC信息比率（如有）
    positive_pct: float = 0.0  # 正IC占比（如有）
    compute_fn: Callable[[np.ndarray], float] | None = field(default=None, repr=False)
    # compute_fn: NAV因子/自定义因子的计算函数，接受nav数组返回float


# ── 来源注册函数 ──────────────────────────────────────────────────────────────


def _register_nav() -> dict[str, FactorDef]:
    """注册30个NAV因子。"""
    from core.factor_utils import FACTOR_DIRECTION

    descriptions: dict[str, tuple[str, str]] = {
        "sharpe": ("年化收益/年化波动", "risk"),
        "sortino": ("年化收益/下行波动", "risk"),
        "calmar": ("年化收益/最大回撤", "risk"),
        "max_dd": ("最大回撤(负值)", "risk"),
        "volatility": ("年化波动率", "risk"),
        "ann_ret": ("年化收益率", "return"),
        "mom_1m": ("近1月动量", "momentum"),
        "mom_3m": ("近3月动量", "momentum"),
        "mom_6m": ("近6月动量", "momentum"),
        "mom_12m": ("近12月动量", "momentum"),
        "mom_weighted": ("加权动量(12m*0.5+6m*0.3+3m*0.2)", "momentum"),
        "vol_adj_mom": ("波动率调整动量", "momentum"),
        "pain_index": ("回撤面积指数", "risk"),
        "recovery_speed": ("回撤恢复速度", "risk"),
        "dd_frequency": ("年化回撤次数(>5%)", "risk"),
        "ulcer_index": ("Ulcer指数(回撤RMS)", "risk"),
        "max_streak": ("最长连胜月数", "return"),
        "consistency": ("月度正收益占比", "return"),
        "skewness": ("日收益偏度", "risk"),
        "omega_ratio": ("Omega比率", "risk"),
        "tail_ratio": ("尾部比率(95%/5%)", "risk"),
        "hit_rate": ("日正收益占比", "return"),
        "max_dd_duration": ("最大回撤持续天数", "risk"),
        "return_autocorr": ("日收益自相关", "risk"),
        "hurst": ("Hurst指数", "risk"),
        "rolling_calmar_2y": ("近2年Calmar", "risk"),
        "avg_monthly_ret": ("月均收益率", "return"),
        "positive_month_pct": ("月度正收益占比", "return"),
        "downside_vol_ratio": ("下行波动/总波动", "risk"),
        "gain_loss_ratio": ("平均盈利/平均亏损", "risk"),
    }

    result: dict[str, FactorDef] = {}
    for name, direction in FACTOR_DIRECTION.items():
        desc, cat = descriptions.get(name, (f"NAV因子:{name}", "nav"))
        result[name] = FactorDef(
            name=name, source="nav", direction=direction,
            computation=desc, category=cat,
        )
    return result


def _register_custom() -> dict[str, FactorDef]:
    """注册8个自定义NAV衍生因子。"""
    from scripts.custom_factors import CUSTOM_FACTORS

    descriptions: dict[str, str] = {
        "nav_dd_recovery": "回撤恢复质量(深度回撤×恢复速度加权)",
        "nav_tail_adj_return": "尾部风险调整收益(年化收益/|5%分位|)",
        "nav_updown_capture": "上下行捕获比(上涨均/下跌均)",
        "nav_dd_pattern": "回撤模式评分(浅+快恢复+少次数)",
        "nav_consistency": "滚动收益一致性(60日正率×(1-CV))",
        "nav_calmar_2y": "近2年Calmar比率",
        "nav_recovery_days": "最大回撤恢复天数(负数=越快越好)",
        "nav_skewness": "收益偏度(正=大涨小跌)",
    }

    result: dict[str, FactorDef] = {}
    for name, (_func, direction) in CUSTOM_FACTORS.items():
        result[name] = FactorDef(
            name=name, source="custom", direction=direction,
            computation=descriptions.get(name, f"自定义因子:{name}"),
            category="nav_derived",
        )
    return result


def _register_static() -> dict[str, FactorDef]:
    """注册11个静态因子。"""
    from core.factor_utils import STATIC_FACTOR_DIRECTION

    descriptions: dict[str, str] = {
        "manager_best_return": "经理历史最佳回报",
        "avg_rating": "平均评级",
        "star5_count": "五星评级机构数",
        "risk_reward_peer_3y": "3年风险收益同行排名",
        "risk_reward_peer_1y": "1年风险收益同行排名",
        "sharpe_xq_1y": "雪球1年Sharpe",
        "profit_prob_1y": "1年盈利概率",
        "profit_prob_3y": "3年盈利概率",
        "fee_rate": "费率(越低越好)",
        "rank_pct_1y": "1年排名百分位(越低越好)",
        "rank_pct_3m": "3月排名百分位(越低越好)",
    }

    result: dict[str, FactorDef] = {}
    for name, direction in STATIC_FACTOR_DIRECTION.items():
        result[name] = FactorDef(
            name=name, source="static", direction=direction,
            computation=descriptions.get(name, f"静态因子:{name}"),
            category="fundamental",
        )
    return result


def _register_json_factors(source: str, dir_path: Path, category: str) -> dict[str, FactorDef]:
    """从JSON因子目录注册因子（扫描一个文件提取字段名）。"""
    result: dict[str, FactorDef] = {}
    skip = frozenset({"date", "top_sectors", "active_sectors"})

    files = sorted(dir_path.glob("*.json"))
    if not files:
        return result

    # 取第一个文件提取字段
    try:
        data = json.loads(files[0].read_text("utf-8"))
    except (json.JSONDecodeError, OSError):
        return result

    for k, v in data.items():
        if k in skip or not isinstance(v, (int, float)):
            continue
        prefixed = f"{source}.{k}"
        # 政策因子：score/real_count正向，fake_count反向
        if source == "policy" and "fake" in k:
            direction = -1
        else:
            direction = 1
        result[prefixed] = FactorDef(
            name=prefixed, source=source, direction=direction,
            computation=f"{source}因子:{k}", category=category,
        )
    return result


def _register_tsfresh(registry_path: Path | None = None) -> dict[str, FactorDef]:
    """从tsfresh_registry.json注册392个自动挖掘因子。"""
    path = registry_path or DATA_DIR / "factor" / "tsfresh" / "tsfresh_registry.json"
    result: dict[str, FactorDef] = {}

    if not path.exists():
        log.warning("tsfresh注册表不存在: %s", path)
        return result

    try:
        data = json.loads(path.read_text("utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        log.warning("tsfresh注册表读取失败: %s", e)
        return result

    factors = data.get("factors", {})
    for key, info in factors.items():
        result[key] = FactorDef(
            name=key, source="tsfresh",
            direction=int(info.get("direction", 1)),
            computation=info.get("computation", ""),
            category="tsfresh",
            mean_ic=float(info.get("mean_ic", 0)),
            icir=float(info.get("icir", 0)),
            positive_pct=float(info.get("positive_pct", 0)),
        )
    return result


# ── 注册表构建 ────────────────────────────────────────────────────────────────


def build_registry(
    include_tsfresh: bool = True,
    tsfresh_min_ic: float = 0.0,
) -> dict[str, FactorDef]:
    """构建完整因子注册表。

    Args:
        include_tsfresh: 是否包含tsfresh因子。
        tsfresh_min_ic: tsfresh因子最小|IC|阈值，低于此值的不注册。

    Returns:
        {因子名: FactorDef} 字典。
    """
    registry: dict[str, FactorDef] = {}

    # NAV因子 (30)
    registry.update(_register_nav())

    # 自定义因子 (8)
    registry.update(_register_custom())

    # 静态因子 (11)
    registry.update(_register_static())

    # JSON因子 (policy/heat/sector/momentum/market)
    factor_daily = DATA_DIR / "factor" / "daily"
    json_sources: list[tuple[str, Path, str]] = [
        ("policy", factor_daily, "policy"),
        ("heat", factor_daily / "report_heat", "report"),
        ("sector", factor_daily / "sector_density", "report"),
        ("momentum", factor_daily / "report_momentum", "report"),
        ("market", factor_daily / "market", "market"),
    ]
    for source, path, cat in json_sources:
        if path.exists():
            registry.update(_register_json_factors(source, path, cat))

    # tsfresh因子 (392)
    if include_tsfresh:
        tsf = _register_tsfresh()
        if tsfresh_min_ic > 0:
            tsf = {k: v for k, v in tsf.items() if abs(v.mean_ic) >= tsfresh_min_ic}
        registry.update(tsf)

    log.info("因子注册表: %d 个因子 (nav=%d custom=%d static=%d json=%d tsfresh=%d)",
             len(registry),
             sum(1 for f in registry.values() if f.source == "nav"),
             sum(1 for f in registry.values() if f.source == "custom"),
             sum(1 for f in registry.values() if f.source == "static"),
             sum(1 for f in registry.values() if f.source in ("policy", "heat", "sector", "momentum", "market")),
             sum(1 for f in registry.values() if f.source == "tsfresh"),
    )
    return registry


# ── 单例 ──────────────────────────────────────────────────────────────────────

_REGISTRY: dict[str, FactorDef] | None = None


def get_registry(**kwargs: object) -> dict[str, FactorDef]:
    """获取全局注册表（单例）。"""
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = build_registry(**kwargs)  # type: ignore[arg-type]
    return _REGISTRY


def reset_registry() -> None:
    """重置注册表（测试用）。"""
    global _REGISTRY
    _REGISTRY = None


# ── 查询工具 ──────────────────────────────────────────────────────────────────


def factors_by_source(registry: dict[str, FactorDef], source: str) -> dict[str, FactorDef]:
    """按来源筛选因子。"""
    return {k: v for k, v in registry.items() if v.source == source}


def factors_by_category(registry: dict[str, FactorDef], category: str) -> dict[str, FactorDef]:
    """按分类筛选因子。"""
    return {k: v for k, v in registry.items() if v.category == category}


def top_ic_factors(registry: dict[str, FactorDef], n: int = 20) -> list[FactorDef]:
    """返回|IC|最大的前N个因子。"""
    return sorted(registry.values(), key=lambda f: abs(f.mean_ic), reverse=True)[:n]


def direction_map(registry: dict[str, FactorDef]) -> dict[str, int]:
    """返回 {因子名: direction} 映射。"""
    return {k: v.direction for k, v in registry.items()}


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    reg = build_registry()

    # 按来源汇总
    by_source: dict[str, list[FactorDef]] = {}
    for f in reg.values():
        by_source.setdefault(f.source, []).append(f)

    print(f"\n{'='*70}")
    print(f"  统一因子注册表 — {len(reg)} 个因子")
    print(f"{'='*70}")
    for src in ["nav", "custom", "static", "policy", "heat", "sector", "momentum", "market", "tsfresh"]:
        factors = by_source.get(src, [])
        if not factors:
            continue
        ics = [abs(f.mean_ic) for f in factors if f.mean_ic != 0]
        avg_ic = sum(ics) / len(ics) if ics else 0
        print(f"  {src:<12s} {len(factors):>4d} 个  平均|IC|={avg_ic:.4f}")

    # Top 10 by IC
    print(f"\n{'='*70}")
    print(f"  Top 10 因子 (|IC|)")
    print(f"{'='*70}")
    for i, f in enumerate(top_ic_factors(reg, 10), 1):
        print(f"  {i:>2d}. {f.name:<40s} IC={f.mean_ic:+.4f} ICIR={f.icir:.2f} src={f.source}")
