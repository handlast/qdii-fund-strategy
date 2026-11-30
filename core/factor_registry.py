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
from typing import Any, Callable, Mapping

import numpy as np

from core.config import DATA_DIR, ROOT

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
    # 可扩展注册协议。旧因子未提供这些字段时保持兼容；政策/研报因子
    # 通过 config/factor_catalog.json 显式填写，避免从任意数值列猜测含义。
    domain: str = ""                 # policy/report/fusion/nav/other
    family: str = ""                 # event/attention/temporal/sector/...
    entity_level: str = "fund"       # market/sector/stock/fund/event
    kind: str = "derived"            # base/derived/diagnostic/fusion
    producer: str = ""               # 生成该因子的程序或函数
    inputs: tuple[str, ...] = ()
    depends_on: tuple[str, ...] = ()
    parameters: tuple[tuple[str, Any], ...] = ()
    expected_direction: int | None = None
    timing_status: str = "not_established"
    lifecycle: str = "active"        # candidate/active/retired
    validation_status: str = "untested"
    selection_status: str = "unselected"
    version: int = 1
    aliases: tuple[str, ...] = ()
    retired_reason: str = ""
    # Proposal metadata is empty for legacy/formal definitions.  A proposal
    # view is always read-only and starts with candidate/untested statuses.
    proposal_id: str = ""
    proposal_origin: str = ""
    candidate_stage: str = ""
    claim_refs: tuple[str, ...] = ()
    target_selector: tuple[tuple[str, Any], ...] = ()
    availability_rule: tuple[tuple[str, Any], ...] = ()
    oos_validation_status: str = "untested"
    version_frozen: bool = False
    selection_eligible: bool = False

    def __post_init__(self) -> None:
        # 旧注册器只填写 source/category；在运行时补齐新维度，保持兼容。
        if not self.domain:
            object.__setattr__(self, "domain", _infer_domain(self.source, self.category))
        if not self.family and self.category:
            object.__setattr__(self, "family", self.category)
        if self.expected_direction is None and self.direction in (-1, 1):
            object.__setattr__(self, "expected_direction", self.direction)


FACTOR_CATALOG_PATH = ROOT / "config" / "factor_catalog.json"


def _infer_domain(source: str, category: str = "") -> str:
    """从旧 source/category 推断域；显式 catalog 的 domain 优先。"""
    if source == "policy" or category.startswith("policy"):
        return "policy"
    if source in {"heat", "sector", "momentum", "report"} or category == "report":
        return "report"
    if source == "fusion" or category == "fusion":
        return "fusion"
    if source in {"nav", "custom", "static", "finta", "composite", "market", "tsfresh", "gp"}:
        return source
    return ""


def _string_tuple(value: object) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(str(item) for item in value if str(item).strip())


def _parameter_tuple(value: object) -> tuple[tuple[str, Any], ...]:
    if not isinstance(value, dict):
        return ()
    return tuple(sorted((str(key), item) for key, item in value.items()))


def _int_or_default(value: object, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _register_catalog_factors(
    catalog_path: Path | None = None,
) -> dict[str, FactorDef]:
    """加载显式因子目录，保留候选和退休定义。"""
    path = catalog_path or FACTOR_CATALOG_PATH
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        log.warning("因子目录读取失败 %s: %s", path, exc)
        return {}

    raw_factors = data.get("factors", []) if isinstance(data, dict) else []
    if isinstance(raw_factors, dict):
        raw_factors = [
            {"name": name, **info}
            for name, info in raw_factors.items()
            if isinstance(info, dict)
        ]
    if not isinstance(raw_factors, list):
        log.warning("因子目录 factors 必须是 list/dict: %s", path)
        return {}

    result: dict[str, FactorDef] = {}
    for raw in raw_factors:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or raw.get("factor_id") or "").strip()
        if not name:
            log.warning("跳过无名称因子目录项: %s", path)
            continue
        if name in result:
            log.warning("跳过重复因子目录项: %s", name)
            continue
        source = str(raw.get("source") or raw.get("domain") or "").strip()
        category = str(raw.get("category") or raw.get("family") or "").strip()
        expected = raw.get("expected_direction")
        expected_direction = None if expected is None else _int_or_default(expected)
        direction = _int_or_default(
            raw.get("direction", expected_direction if expected_direction is not None else 0)
        )
        result[name] = FactorDef(
            name=name,
            source=source,
            direction=direction,
            computation=str(raw.get("computation") or ""),
            category=category,
            mean_ic=float(raw.get("mean_ic", 0.0) or 0.0),
            icir=float(raw.get("icir", 0.0) or 0.0),
            positive_pct=float(raw.get("positive_pct", 0.0) or 0.0),
            wf_oos_ic=float(raw.get("wf_oos_ic", 0.0) or 0.0),
            wf_oos_icir=float(raw.get("wf_oos_icir", 0.0) or 0.0),
            wf_oos_decay=float(raw.get("wf_oos_decay", 0.0) or 0.0),
            domain=str(raw.get("domain") or _infer_domain(source, category)),
            family=str(raw.get("family") or category),
            entity_level=str(raw.get("entity_level") or "fund"),
            kind=str(raw.get("kind") or "derived"),
            producer=str(raw.get("producer") or ""),
            inputs=_string_tuple(raw.get("inputs")),
            depends_on=_string_tuple(raw.get("depends_on")),
            parameters=_parameter_tuple(raw.get("parameters")),
            expected_direction=expected_direction,
            timing_status=str(raw.get("timing_status") or "not_established"),
            lifecycle=str(raw.get("lifecycle") or "candidate"),
            validation_status=str(raw.get("validation_status") or "untested"),
            selection_status=str(raw.get("selection_status") or "unselected"),
            version=max(1, _int_or_default(raw.get("version"), 1)),
            aliases=_string_tuple(raw.get("aliases")),
            retired_reason=str(raw.get("retired_reason") or ""),
        )
    return result


def factor_to_dict(factor: FactorDef) -> dict[str, object]:
    """将注册定义转换成稳定的 API/前端元数据。"""
    return {
        "name": factor.name,
        "source": factor.source,
        "direction": factor.direction,
        "computation": factor.computation,
        "category": factor.category,
        "domain": factor.domain,
        "family": factor.family,
        "entity_level": factor.entity_level,
        "kind": factor.kind,
        "producer": factor.producer,
        "inputs": list(factor.inputs),
        "depends_on": list(factor.depends_on),
        "parameters": dict(factor.parameters),
        "expected_direction": factor.expected_direction,
        "timing_status": factor.timing_status,
        "lifecycle": factor.lifecycle,
        "validation_status": factor.validation_status,
        "selection_status": factor.selection_status,
        "version": factor.version,
        "aliases": list(factor.aliases),
        "retired_reason": factor.retired_reason,
        "proposal_id": factor.proposal_id,
        "proposal_origin": factor.proposal_origin,
        "proposal_source": factor.proposal_origin,
        # `origin` is a compact API alias used by proposal consumers.
        "origin": factor.proposal_origin,
        "candidate_stage": factor.candidate_stage,
        "claim_refs": list(factor.claim_refs),
        "target_selector": dict(factor.target_selector),
        "availability_rule": dict(factor.availability_rule),
        "oos_validation_status": factor.oos_validation_status,
        "version_frozen": factor.version_frozen,
        "selection_eligible": factor.selection_eligible,
        "mean_ic": factor.mean_ic,
        "icir": factor.icir,
        "positive_pct": factor.positive_pct,
        "wf_oos_ic": factor.wf_oos_ic,
        "wf_oos_icir": factor.wf_oos_icir,
        "wf_oos_decay": factor.wf_oos_decay,
    }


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


def _register_kline_proxy() -> dict[str, FactorDef]:
    """Register explicit benchmark-OHLCV factors as research-only market factors.

    These definitions must not be mistaken for fund factors: the actual
    producer requires a separately identified benchmark proxy and records its
    coverage metadata.  ``entity_level=market`` also keeps them out of the
    fund-level registration path.
    """

    definitions = {
        "kline_proxy.atr_pct_14": (-1, "14日真实波幅/收盘价（基准K线proxy）"),
        "kline_proxy.adx_14": (1, "14日ADX趋势强度（基准K线proxy）"),
        "kline_proxy.obv_ratio_60": (1, "OBV/60日OBV均值（基准K线proxy）"),
    }
    return {
        name: FactorDef(
            name=name,
            source="kline_proxy",
            direction=direction,
            computation=description,
            category="market_technical_proxy",
            domain="market",
            family="kline_proxy",
            entity_level="market",
            # Diagnostic registration only; it is not eligible for selection
            # until proxy coverage and out-of-sample validation are approved.
            kind="diagnostic",
            producer="core.kline_proxy.compute_kline_proxy_factors",
            timing_status="not_established",
            lifecycle="candidate",
            validation_status="untested",
            selection_status="research_only",
            oos_validation_status="untested",
            selection_eligible=False,
            version_frozen=False,
        )
        for name, (direction, description) in definitions.items()
    }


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
    """读取 GP 研究注册表；未显式晋级的候选永远保持 research-only。"""
    path = registry_path or DATA_DIR / "factor" / "gp" / "gp_factors.json"
    result: dict[str, FactorDef] = {}

    if not path.exists():
        return result

    try:
        data = json.loads(path.read_text("utf-8"))
    except (json.JSONDecodeError, OSError):
        return result

    factors = data.get("factors", [])
    if not isinstance(factors, list):
        return result
    for item in factors:
        if not isinstance(item, dict):
            continue
        name = item.get("name", "")
        if not name:
            continue
        try:
            direction = 1 if int(item.get("direction", 1)) >= 0 else -1
        except (TypeError, ValueError):
            direction = 1
        source_factors = item.get("source_factors", item.get("inputs", []))
        if not isinstance(source_factors, (list, tuple)):
            source_factors = []
        lifecycle = str(item.get("lifecycle") or "candidate")
        validation_status = str(item.get("validation_status") or "untested")
        oos_status = str(item.get("oos_validation_status") or "untested")
        result[name] = FactorDef(
            name=name, source="gp",
            direction=direction,
            computation=item.get("expression", ""),
            category="evolved",
            domain="nav",
            family="gp_expression",
            entity_level="fund",
            kind="derived",
            producer=item.get("producer", "scripts/factor_promotion.py"),
            inputs=tuple(str(value) for value in source_factors),
            lifecycle=lifecycle,
            validation_status=validation_status,
            selection_status=str(item.get("selection_status") or "research_only"),
            oos_validation_status=oos_status,
            version_frozen=bool(item.get("version_frozen", False)),
            selection_eligible=bool(item.get("selection_eligible", False)),
            mean_ic=float(item.get("oos_ic", 0) or 0),
            wf_oos_ic=float(item.get("oos_ic", 0) or 0),
            candidate_stage="research_registered",
        )
    return result


def save_gp_factor(
    name: str,
    expression: str,
    direction: int = 1,
    oos_ic: float = 0.0,
    metadata: Mapping[str, object] | None = None,
) -> None:
    """保存一个 research-only GP 候选，兼容旧调用方。"""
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
        "lifecycle": "candidate",
        "validation_status": "untested",
        "oos_validation_status": "untested",
        "selection_status": "research_only",
        "version_frozen": False,
        "selection_eligible": False,
    }
    if metadata:
        allowed = {
            "candidate_id", "oos_windows", "oos_positive_pct", "source_factors",
            "source_artifact", "source_artifact_sha256", "research_approved",
            "approved_by", "approved_at", "decision_note",
        }
        entry.update({key: value for key, value in metadata.items() if key in allowed})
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


def _register_proposal_factors(
    proposal_path: Path | None = None,
    existing_names: set[str] | None = None,
) -> dict[str, FactorDef]:
    """Load proposal records as read-only candidate definitions.

    This adapter never executes ``operator_spec``.  It only exposes metadata
    to research/API consumers; calculation and promotion are later stages.
    """
    try:
        from core.policy_store import load_factor_proposals

        proposals = load_factor_proposals(proposal_path) if proposal_path else load_factor_proposals()
    except Exception as exc:
        log.warning("因子提案池读取失败: %s", exc)
        return {}

    from core.policy_contracts import canonical_json

    result: dict[str, FactorDef] = {}
    for proposal in proposals:
        status = proposal.status
        lifecycle = "candidate" if status == "research_candidate" else "retired"
        validation_status = "untested"
        if status == "rejected":
            validation_status = "rejected"
        candidate_stage = status
        direction = proposal.expected_direction if proposal.expected_direction in (-1, 1) else 0
        name = proposal.factor_name
        # A formal/catalog definition must never be overwritten.  A later
        # proposal version gets a stable versioned candidate key instead.
        key = name
        if key in result or key in (existing_names or set()):
            key = f"{name}@v{proposal.version}"
        candidate = FactorDef(
            name=key,
            source=proposal.domain,
            direction=direction,
            computation=canonical_json(proposal.operator_spec),
            category=proposal.family,
            domain=proposal.domain,
            family=proposal.family,
            entity_level=proposal.entity_level,
            kind="derived",
            producer=f"proposal:{proposal.proposal_id}",
            inputs=tuple(proposal.inputs),
            depends_on=tuple(proposal.claim_refs),
            parameters=_parameter_tuple(proposal.parameters),
            expected_direction=proposal.expected_direction,
            timing_status="not_established",
            lifecycle=lifecycle,
            validation_status=validation_status,
            selection_status="research_only",
            version=proposal.version,
            proposal_id=proposal.proposal_id,
            proposal_origin=proposal.origin,
            candidate_stage=candidate_stage,
            claim_refs=tuple(proposal.claim_refs),
            target_selector=_parameter_tuple(proposal.target_selector),
            availability_rule=_parameter_tuple(proposal.availability_rule),
            oos_validation_status="untested",
            version_frozen=False,
            selection_eligible=False,
        )
        result[key] = candidate
    return result


# ── 注册表构建 ────────────────────────────────────────────────────────────────


def build_registry(
    include_tsfresh: bool = False,
    tsfresh_min_ic: float = 0.0,
    proposal_path: Path | None = None,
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

    # 政策/研报使用显式目录。目录只控制定义，不代表已通过IC或已被模型选中。
    catalog = _register_catalog_factors()
    registry.update(catalog)
    catalog_sources = {
        factor.source
        for factor in catalog.values()
        if factor.domain in {"policy", "report", "fusion", "market"}
    }

    proposal_factors = _register_proposal_factors(proposal_path, existing_names=set(registry))
    for name, factor in proposal_factors.items():
        # Keep catalog/legacy definitions authoritative.  Only a genuinely
        # new proposal name is admitted to the candidate view.
        if name in registry:
            log.warning("跳过会覆盖现有因子的提案: %s", name)
            continue
        registry[name] = factor

    # JSON因子。旧 source 没有显式目录时保留自动发现兼容路径；政策/研报
    # 一旦进入目录，新增字段必须显式登记，避免诊断列被误当成因子。
    factor_daily = DATA_DIR / "factor" / "daily"
    json_sources: list[tuple[str, Path, str]] = [
        ("policy", factor_daily, "policy"),
        ("heat", factor_daily / "report_heat", "report"),
        ("sector", factor_daily / "sector_density", "report"),
        ("momentum", factor_daily / "report_momentum", "report"),
        ("market", factor_daily / "market", "market"),
    ]
    for source, path, cat in json_sources:
        if source in catalog_sources:
            continue
        if path.exists():
            registry.update(_register_json_factors(source, path, cat))

    # finta技术指标因子 (15)
    registry.update(_register_finta())

    # Explicit benchmark OHLCV proxy factors (research-only; not fund NAV).
    registry.update(_register_kline_proxy())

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

    log.info("因子注册表: %d 个因子 (nav=%d custom=%d static=%d finta=%d composite=%d catalog=%d json=%d mined=%d tsfresh=%d gp=%d)",
             len(registry),
             sum(1 for f in registry.values() if f.source == "nav"),
             sum(1 for f in registry.values() if f.source == "custom"),
             sum(1 for f in registry.values() if f.source == "static"),
             sum(1 for f in registry.values() if f.source == "finta"),
             sum(1 for f in registry.values() if f.source == "composite"),
             len(catalog),
             sum(
                 1
                 for f in registry.values()
                 if f.source in ("policy", "heat", "sector", "momentum", "market")
                 and f.source not in catalog_sources
             ),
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


def factors_by_domain(registry: dict[str, FactorDef], domain: str) -> dict[str, FactorDef]:
    """按政策/研报/融合等业务域筛选因子。"""
    return {k: v for k, v in registry.items() if v.domain == domain}


def factors_by_lifecycle(
    registry: dict[str, FactorDef],
    lifecycle: str,
) -> dict[str, FactorDef]:
    """按 candidate/active/retired 生命周期筛选因子。"""
    return {k: v for k, v in registry.items() if v.lifecycle == lifecycle}


def selectable_factors(registry: dict[str, FactorDef]) -> dict[str, FactorDef]:
    """返回不属于诊断列且未退休/拒绝的候选集合。"""
    return {
        k: v
        for k, v in registry.items()
        if v.kind != "diagnostic"
        and v.lifecycle != "retired"
        and v.validation_status != "rejected"
    }


def selection_eligible_factors(registry: dict[str, FactorDef]) -> dict[str, FactorDef]:
    """Return only definitions that passed timing/OOS checks and are frozen.

    ``selectable_factors`` retains its historical broad candidate semantics.
    This stricter view is the only one intended for formal factor selection.
    """
    passed = {"pass", "passed", "validated", "verified"}
    timing_passed = {"established", "validated", "verified", "passed"}
    return {
        name: factor
        for name, factor in registry.items()
        if factor.kind != "diagnostic"
        and factor.lifecycle == "active"
        and factor.validation_status in passed
        and factor.oos_validation_status in passed
        and factor.timing_status in timing_passed
        and factor.selection_status in {"eligible", "selection_eligible"}
        and factor.version_frozen
        and (factor.selection_eligible or not factor.proposal_id)
    }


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
