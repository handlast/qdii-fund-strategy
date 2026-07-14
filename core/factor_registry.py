"""统一因子注册表：汇总10个来源的全部因子，供回测/IC测试/组合优化使用。

来源：
    1. nav (30)         — core/factor_utils.compute_nav_factors
    2. custom (8)       — scripts/custom_factors.CUSTOM_FACTORS
    3. static (11)      — 雪球+经理因子
    4. policy (5)       — LLM政策评分
    5. heat (11)        — 研报热力因子
    6. sector (14)      — 行业密度因子
    7. momentum (6)     — 评级动量因子
    8. market (13)      — 市场行情因子
    9. mined (24)       — 政策信号挖掘因子（关键词+跨日模式）
   10. tsfresh (392)    — 自动挖掘因子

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
    wf_oos_ic: float = 0.0    # walk-forward样本外IC
    wf_oos_icir: float = 0.0  # walk-forward样本外ICIR
    wf_oos_decay: float = 0.0 # walk-forward衰减率
    compute_fn: Callable[[np.ndarray], float] | None = field(default=None, repr=False)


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


def _register_composite() -> dict[str, FactorDef]:
    """注册8个二阶组合因子。"""
    from core.factor_utils import COMPOSITE_FACTOR_DIRECTION

    descriptions: dict[str, tuple[str, str]] = {
        "composite_quality": ("质量分=sharpe×consistency×hit_rate", "composite"),
        "composite_risk_adj_mom": ("风险调整动量=vol_adj_mom×gain_loss_ratio", "composite"),
        "composite_tail_safe": ("尾部安全收益=ann_ret×tail_ratio/(1+ulcer)", "composite"),
        "composite_trend": ("趋势强度=mom_weighted×hurst×(1-dd_freq/10)", "composite"),
        "composite_defensive": ("防御α=sortino×omega×positive_month_pct", "composite"),
        "composite_resilience": ("回撤韧性=recovery_speed×consistency/(1+max_dd_dur/365)", "composite"),
        "composite_mom_quality": ("动量质量=mom_6m×sharpe/volatility", "composite"),
        "composite_compound": ("稳定复利=avg_monthly_ret×positive_month_pct×(1-downside_vol_ratio)", "composite"),
        "composite_evolved_mom_quality": ("进化因子=|mom_1m|×gain_loss_ratio(gplearn)", "composite"),
    }

    result: dict[str, FactorDef] = {}
    for name, direction in COMPOSITE_FACTOR_DIRECTION.items():
        desc, cat = descriptions.get(name, (f"组合因子:{name}", "composite"))
        result[name] = FactorDef(
            name=name, source="composite", direction=direction,
            computation=desc, category=cat,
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
    skip = frozenset({"date", "top_sectors", "active_sectors", "items", "item_count", "policy_scored_count"})

    files = sorted(dir_path.glob("*.json"))
    if not files:
        return result

    # 取最后一个有数据的文件提取字段
    data = None
    for f in reversed(files):
        try:
            d = json.loads(f.read_text("utf-8"))
            if isinstance(d, dict) and d.get("date"):
                data = d
                break
        except (json.JSONDecodeError, OSError):
            continue
    if data is None:
        return result

    for k, v in data.items():
        if k in skip or not isinstance(v, (int, float)):
            continue
        prefixed = f"{source}.{k}"
        direction = -1 if ("fake" in k or "negative" in k) else 1
        result[prefixed] = FactorDef(
            name=prefixed, source=source, direction=direction,
            computation=f"{source}因子:{k}", category=category,
        )

    # 新格式：嵌套 policy dict 中的因子
    if source == "policy":
        p = data.get("policy", {})
        if p:
            for k in ("composite", "count", "positive", "negative"):
                if k in p and isinstance(p[k], (int, float)):
                    prefixed = f"policy.{k}"
                    direction = -1 if k == "negative" else 1
                    result[prefixed] = FactorDef(
                        name=prefixed, source="policy", direction=direction,
                        computation=f"政策因子:{k}", category="policy",
                    )
            # 行业因子
            sectors = p.get("sectors", {})
            if isinstance(sectors, dict):
                for sector, val in sectors.items():
                    if isinstance(val, (int, float)):
                        result[f"policy.sector.{sector}"] = FactorDef(
                            name=f"policy.sector.{sector}", source="policy",
                            direction=1, computation=f"政策行业分:{sector}", category="policy_sector",
                        )

    return result


def _register_finta() -> dict[str, FactorDef]:
    """注册15个finta技术指标因子（市场级）。"""
    from core.factor_utils import FINTA_FACTOR_DIRECTION

    descriptions: dict[str, str] = {
        "rsi_14": "14日RSI相对强弱指数",
        "macd": "MACD柱",
        "macd_signal": "MACD信号线",
        "stoch": "随机指标K值",
        "cci": "商品通道指数",
        "roc": "12日变化率",
        "ao": "动量振荡器",
        "ema_12": "12日EMA",
        "ema_26": "26日EMA",
        "adx": "平均趋向指数",
        "bb_width": "布林带宽度",
        "atr_pct": "ATR/收盘价",
        "obv_pct": "OBV/60日均OBV",
        "adl_pct": "ADL/60日均ADL",
        "efi_pct": "EFI/60日均EFI",
    }

    result: dict[str, FactorDef] = {}
    for name, direction in FINTA_FACTOR_DIRECTION.items():
        result[name] = FactorDef(
            name=name, source="finta", direction=direction,
            computation=descriptions.get(name, f"finta因子:{name}"),
            category="market_technical",
        )
    return result


def _register_mined() -> dict[str, FactorDef]:
    """注册从政策新闻挖掘的因子（关键词密度+跨日模式）。"""
    result: dict[str, FactorDef] = {}
    mined_dir = DATA_DIR / "factor" / "mined"

    # 关键词因子
    kw_file = mined_dir / "keyword_factors_daily.csv"
    if kw_file.exists():
        import pandas as pd
        df = pd.read_csv(kw_file, nrows=1)
        kw_descriptions: dict[str, tuple[str, int]] = {
            "kw_subsidy_hits": ("补贴/补助/财政支持命中", 1),
            "kw_tax_hits": ("减税/免税/税收优惠命中", 1),
            "kw_bond_hits": ("专项债/地方债命中", 1),
            "kw_soe_hits": ("国企/央企/国资命中", 1),
            "kw_political_hits": ("政治局/国务院/中央命中", 1),
            "kw_monetary_hits": ("降准/降息/MLF命中", 1),
            "kw_regulation_hits": ("监管/规范/整顿命中", -1),
            "kw_reform_hits": ("改革/开放/试点命中", 1),
            "kw_infrastructure_hits": ("基建/新基建命中", 1),
            "kw_consumption_hits": ("消费/内需命中", 1),
            "kw_technology_hits": ("科技/芯片/AI命中", 1),
            "kw_energy_hits": ("能源/新能源/碳中和命中", 1),
            "kw_healthcare_hits": ("医疗/医药/集采命中", 1),
            "kw_real_estate_hits": ("房地产/楼市命中", -1),
            "kw_agriculture_hits": ("农业/粮食/乡村振兴命中", 1),
            "kw_bullish_hits": ("看多关键词数", 1),
            "kw_bearish_hits": ("看空关键词数", -1),
            "kw_sentiment_ratio": ("情绪比率(bull/(bull+bear))", 1),
        }
        for col in df.columns:
            if col in kw_descriptions:
                desc, direction = kw_descriptions[col]
                result[f"kw.{col}"] = FactorDef(
                    name=f"kw.{col}", source="mined", direction=direction,
                    computation=desc, category="policy_keyword",
                )

    # 跨日模式因子
    cross_file = mined_dir / "cross_day_factors.csv"
    if cross_file.exists():
        import pandas as pd
        df = pd.read_csv(cross_file, nrows=1)
        cross_descriptions: dict[str, tuple[str, int]] = {
            "policy_acceleration": ("政策加速度(real_count变化)", 1),
            "composite_momentum_7d": ("7日综合分动量", 1),
            "sector_concentration": ("行业集中度(1/活跃行业数)", 1),
            "policy_streak": ("连续有真政策天数", 1),
            "score_volatility_7d": ("7日分数波动", -1),
            "real_fake_ratio": ("真假政策比率", 1),
        }
        for col in df.columns:
            if col in cross_descriptions:
                desc, direction = cross_descriptions[col]
                result[f"cross.{col}"] = FactorDef(
                    name=f"cross.{col}", source="mined", direction=direction,
                    computation=desc, category="policy_pattern",
                )

    return result


def _register_tsfresh(registry_path: Path | None = None) -> dict[str, FactorDef]:
    """从tsfresh_registry.json注册自动挖掘因子，合并walk-forward稳定性数据。"""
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

    # 加载walk-forward稳定性数据（如有）
    stability_path = DATA_DIR / "factor" / "tsfresh" / "tsfresh_stability.json"
    stability: dict[str, dict] = {}
    if stability_path.exists():
        try:
            stab_list = json.loads(stability_path.read_text("utf-8"))
            stability = {item["feature"]: item for item in stab_list}
        except Exception as e:
            log.debug("tsfresh稳定性数据读取失败: %s", e)

    factors = data.get("factors", {})
    for key, info in factors.items():
        stab = stability.get(key, {})
        result[key] = FactorDef(
            name=key, source="tsfresh",
            direction=int(info.get("direction", 1)),
            computation=info.get("computation", ""),
            category="tsfresh",
            mean_ic=float(info.get("mean_ic", 0)),
            icir=float(info.get("icir", 0)),
            positive_pct=float(info.get("positive_pct", 0)),
            wf_oos_ic=float(stab.get("oos_ic", 0)),
            wf_oos_icir=float(stab.get("oos_icir", 0)),
            wf_oos_decay=float(stab.get("oos_decay", 0)),
        )
    return result


def _register_gp(registry_path: Path | None = None) -> dict[str, FactorDef]:
    """从gp_factors.json注册GP进化因子。"""
    path = registry_path or DATA_DIR / "factor" / "gp" / "gp_factors.json"
    result: dict[str, FactorDef] = {}

    if not path.exists():
        return result

    try:
        data = json.loads(path.read_text("utf-8"))
    except (json.JSONDecodeError, OSError):
        return result

    for item in data.get("factors", []):
        name = item.get("name", "")
        if not name:
            continue
        result[name] = FactorDef(
            name=name, source="gp",
            direction=int(item.get("direction", 1)),
            computation=item.get("expression", ""),
            category="evolved",
            mean_ic=float(item.get("oos_ic", 0)),
        )
    return result


def save_gp_factor(name: str, expression: str, direction: int = 1, oos_ic: float = 0.0) -> None:
    """保存GP进化因子到gp_factors.json。"""
    gp_dir = DATA_DIR / "factor" / "gp"
    gp_dir.mkdir(parents=True, exist_ok=True)
    path = gp_dir / "gp_factors.json"

    data: dict = {"factors": []}
    if path.exists():
        try:
            data = json.loads(path.read_text("utf-8"))
        except (json.JSONDecodeError, OSError):
            pass

    # 去重：同名则更新
    factors = data.get("factors", [])
    existing = [i for i, f in enumerate(factors) if f.get("name") == name]
    entry = {
        "name": name,
        "expression": expression,
        "direction": direction,
        "oos_ic": round(oos_ic, 6),
    }
    if existing:
        factors[existing[0]] = entry
    else:
        factors.append(entry)
    data["factors"] = factors

    try:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as e:
        log.error("GP因子保存失败 %s: %s", name, e)
        raise
    log.info("GP因子已保存: %s", name)


# ── 注册表构建 ────────────────────────────────────────────────────────────────


def build_registry(
    include_tsfresh: bool = False,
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

    # finta技术指标因子 (15)
    registry.update(_register_finta())

    # 二阶组合因子 (8)
    registry.update(_register_composite())

    # 挖掘因子 (keyword + cross-day)
    registry.update(_register_mined())

    # tsfresh因子 (392)
    if include_tsfresh:
        tsf = _register_tsfresh()
        if tsfresh_min_ic > 0:
            tsf = {k: v for k, v in tsf.items() if abs(v.mean_ic) >= tsfresh_min_ic}
        registry.update(tsf)

    # GP进化因子
    registry.update(_register_gp())

    log.info("因子注册表: %d 个因子 (nav=%d custom=%d static=%d finta=%d composite=%d json=%d mined=%d tsfresh=%d gp=%d)",
             len(registry),
             sum(1 for f in registry.values() if f.source == "nav"),
             sum(1 for f in registry.values() if f.source == "custom"),
             sum(1 for f in registry.values() if f.source == "static"),
             sum(1 for f in registry.values() if f.source == "finta"),
             sum(1 for f in registry.values() if f.source == "composite"),
             sum(1 for f in registry.values() if f.source in ("policy", "heat", "sector", "momentum", "market")),
             sum(1 for f in registry.values() if f.source == "mined"),
             sum(1 for f in registry.values() if f.source == "tsfresh"),
             sum(1 for f in registry.values() if f.source == "gp"),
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
    for src in ["nav", "custom", "static", "finta", "composite", "policy", "heat", "sector", "momentum", "market", "mined", "tsfresh"]:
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
