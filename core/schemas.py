"""数据格式校验：signal_keywords.json 和 policy output。

用法：
    from core.schemas import validate_keywords, validate_policy_output
    validate_keywords(data)          # 校验关键词JSON
    validate_policy_output(data)     # 校验政策信号/因子输出（items可选）
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Literal, TypedDict


# ── 显式类型声明 ───────────────────────────────────────────────────────────

class SignalExtract(TypedDict):
    """_extract_signals() 返回值。"""
    sentiment: int
    bullish_count: int
    bearish_count: int
    sectors: list[str]
    stock_codes: list[str]


# 申万一级行业（policy/extraction/news 的 LLM 字段共用）。主题关键词的
# REQUIRED_SECTORS 仍用于 signal_keywords.json，不能代替这份产品枚举。
STANDARD_SECTORS = (
    "农林牧渔", "基础化工", "钢铁", "有色金属", "电子", "汽车", "家用电器",
    "食品饮料", "纺织服饰", "轻工制造", "医药生物", "公用事业", "交通运输",
    "房地产", "商贸零售", "社会服务", "银行", "非银金融", "综合",
    "建筑材料", "建筑装饰", "电力设备", "机械设备", "国防军工", "计算机",
    "传媒", "通信", "煤炭", "石油石化", "环保", "美容护理",
)

POLICY_DIRECTIONS = frozenset({"positive", "negative", "neutral"})
SECTOR_IMPACT_LABELS = frozenset({"利好", "利空", "中性"})
POLICY_DIMENSION_KEYS = ("fund_scale", "landing_speed", "duration", "certainty", "surprise")


def normalize_llm_bool(value: object) -> bool:
    """将 LLM 布尔字段安全归一化；容器和数字等 malformed 值一律为 False。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes"}
    return False


def normalize_finite_float(
    value: object,
    *,
    default: float = 0.0,
    lower: float | None = None,
    upper: float | None = None,
) -> float:
    """返回有限数，并在提供范围时限制到合法区间。"""
    try:
        parsed_default = float(default)
    except (TypeError, ValueError, OverflowError):
        parsed_default = 0.0
    if not math.isfinite(parsed_default):
        parsed_default = 0.0
    if isinstance(value, bool):
        result = parsed_default
    else:
        try:
            result = float(value)
        except (TypeError, ValueError, OverflowError):
            result = parsed_default
        if not math.isfinite(result):
            result = parsed_default
    if lower is not None:
        result = max(result, lower)
    if upper is not None:
        result = min(result, upper)
    return float(result)


def normalize_policy_score(value: object) -> float:
    """归一化 policy score；保留既有 [-10, 10] 合法范围。"""
    return normalize_finite_float(value, default=0.0, lower=-10.0, upper=10.0)


def normalize_policy_direction(value: object) -> str:
    if isinstance(value, str):
        direction = value.strip().lower()
        if direction in POLICY_DIRECTIONS:
            return direction
    return "neutral"


def normalize_sector_list(value: object) -> list[str]:
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, list):
        values = value
    else:
        return []
    return [item.strip() for item in values if isinstance(item, str) and item.strip() in STANDARD_SECTORS]


def normalize_policy_dimensions(value: object) -> dict[str, dict[str, object]]:
    result: dict[str, dict[str, object]] = {}
    source = value if isinstance(value, dict) else {}
    for key in POLICY_DIMENSION_KEYS:
        detail = source.get(key)
        if not isinstance(detail, dict):
            result[key] = {"value": 5.0, "reason": "默认值"}
            continue
        result[key] = {
            "value": normalize_finite_float(detail.get("value", 5), default=5, lower=0, upper=10),
            "reason": str(detail.get("reason", ""))[:50],
        }
    return result


def normalize_policy_sector_details(value: object) -> dict[str, dict[str, object]]:
    if not isinstance(value, dict):
        return {}
    result: dict[str, dict[str, object]] = {}
    for sector, detail in value.items():
        if not isinstance(sector, str) or sector not in STANDARD_SECTORS or not isinstance(detail, dict):
            continue
        result[sector] = {
            "impact": normalize_finite_float(detail.get("impact", 0.5), default=0.5, lower=0, upper=1),
            "mechanism": str(detail.get("mechanism", ""))[:60],
        }
    return result


def normalize_policy_impacts(value: object) -> list[dict[str, object]]:
    if not isinstance(value, list):
        return []
    result: list[dict[str, object]] = []
    for detail in value:
        if not isinstance(detail, dict):
            continue
        sector = detail.get("sector")
        if not isinstance(sector, str) or sector not in STANDARD_SECTORS:
            continue
        score = int(normalize_finite_float(detail.get("score", 0), default=0, lower=-3, upper=3))
        result.append({"sector": sector, "score": score})
    return result


def normalize_confidence(value: object) -> float:
    return normalize_finite_float(value, default=0.0, lower=0.0, upper=1.0)


def normalize_sentiment(value: object) -> str:
    return value if isinstance(value, str) and value in {"看多", "看空", "中性"} else "中性"


def normalize_risk_flags(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def normalize_sector_impact(value: object) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    return {
        sector: impact
        for sector, impact in value.items()
        if isinstance(sector, str)
        and sector in STANDARD_SECTORS
        and isinstance(impact, str)
        and impact in SECTOR_IMPACT_LABELS
    }


def normalize_numeric_sector_impacts(value: object) -> dict[str, float]:
    if not isinstance(value, dict):
        return {}
    return {
        sector: normalize_finite_float(impact, default=0.0, lower=0.0, upper=1.0)
        for sector, impact in value.items()
        if isinstance(sector, str) and sector in STANDARD_SECTORS
    }


class ReportItem(TypedDict):
    """研报信号条目。"""
    source: str
    stock_code: str
    title: str
    rating: str
    broker: str
    date: str
    pdf_url: str
    eps: float
    pe: float
    sentiment: int
    bullish_count: int
    bearish_count: int
    sectors: list[str]
    stock_codes: list[str]


class NewsItem(TypedDict, total=False):
    """新闻信号条目（字段可选，因不同来源字段不同）。"""
    source: str
    date: str
    title: str
    content: str
    sentiment: int
    bullish_count: int
    bearish_count: int
    sectors: list[str]
    stock_codes: list[str]
    classification: str
    adjusted_score: float
    direction: Literal["positive", "negative"]
    duration_weight: float
    speed_weight: float
    # 五维评分表（LLM输出）
    dimensions: dict[str, dict[str, object]] | None
    sector_details: dict[str, dict[str, object]]


class DailyAggregate(TypedDict):
    """aggregate_daily() 返回值。"""
    policy_total_score: float
    policy_composite_score: float
    policy_real_count: int
    policy_fake_count: int
    policy_report_count: int  # 旧混合文件中的研报项数，仅兼容诊断，不参与政策因子
    policy_scored_count: int  # 有五维评分的真政策数
    active_sectors: str
    # 五维评分均值（0-10，仅confirmed_real条目）
    policy_fund_scale: float
    policy_landing_speed: float
    policy_duration: float
    policy_certainty: float
    policy_surprise: float
    # 五维滚动因子（7天窗口，由 compute_rolling_policy_factors 补充）
    policy_fund_scale_7d_max: float
    policy_fund_scale_7d_ema: float
    policy_landing_speed_7d_max: float
    policy_landing_speed_7d_ema: float
    policy_duration_7d_max: float
    policy_duration_7d_ema: float
    policy_certainty_7d_max: float
    policy_certainty_7d_ema: float
    policy_surprise_7d_max: float
    policy_surprise_7d_ema: float
    # 五维滚动z-score（60天窗口，消除LLM校准漂移）
    policy_fund_scale_zscore: float
    policy_landing_speed_zscore: float
    policy_duration_zscore: float
    policy_certainty_zscore: float
    policy_surprise_zscore: float


class ReportRawItem(TypedDict):
    """研报原始条目（批量拉取存储用）。"""
    stock_code: str
    title: str
    rating: str
    broker: str
    date: str
    pdf_url: str
    eps: float
    pe: float
    eps_next: float
    pe_next: float
    eps_2y: float
    pe_2y: float
    industry: str


class DailyReportHeat(TypedDict):
    """每日研报热力因子。"""
    date: str
    report_count: int
    bull_count: int
    bear_count: int
    bull_ratio: float
    eps_mean: float
    pe_mean: float
    unique_stocks: int
    unique_brokers: int
    top_sectors: dict[str, int]
    consensus_score: float


class SectorReportDensity(TypedDict):
    """行业研报密度因子。"""
    date: str
    sector: str
    report_count: int
    report_attention_surge: int
    report_attention_surprise: float
    report_attention_breadth: float
    report_attention_confirmation: float
    bull_count: int
    bear_count: int
    bull_ratio: float
    eps_mean: float
    pe_mean: float
    stock_count: int
    # 衍生因子（7日滚动）
    heat_7d: float              # 近7天研报数占全市场比例
    momentum: float             # 近7天report_count线性回归斜率，行业缺席日按0计
    eps_revision: float         # eps_mean_today - eps_mean_7d_avg
    rotation_signal: int        # 连续出现在Top5行业的天数
    breadth: float              # stock_count / 当前及之前59个有研报日的滚动最大值
    eps_upgrade_rate: float     # EPS上调股票数 / 覆盖股票数
    new_coverage_count: int     # 该行业新被覆盖的股票数
    broker_concentration: float # Top3券商研报数 / 该行业总研报数
    report_share_chg: float     # 该行业研报占比 - 7日前占比


class KlineItem(TypedDict):
    """单根K线。"""
    date: str
    open: float
    close: float
    high: float
    low: float
    volume: int
    amount: float
    pct_chg: float
    turnover: float


class IndexKlineItem(TypedDict):
    """指数K线（无换手率/成交额）。"""
    date: str
    open: float
    close: float
    high: float
    low: float
    volume: int


class StockMarketData(TypedDict):
    """单只股票行情数据。"""
    code: str
    report_count: int
    fetched_at: str
    kline_count: int
    klines: list[KlineItem]


class IndexMarketData(TypedDict):
    """指数行情数据。"""
    symbol: str
    name: str
    fetched_at: str
    kline_count: int
    klines: list[IndexKlineItem]


class StockListData(TypedDict):
    """股票列表缓存。"""
    updated_at: str
    total: int
    codes: dict[str, int]


class MarketFactor(TypedDict):
    """市场行情因子（日频）。"""
    date: str
    # 指数级
    momentum_5d: float          # 沪深300 5日收益率
    momentum_20d: float         # 沪深300 20日收益率
    volatility_20d: float       # 沪深300 20日波动率
    volume_chg: float           # 沪深300 成交量/7日均量
    max_drawdown_20d: float     # 沪深300 20日最大回撤
    # 市场宽度（个股聚合）
    advance_ratio: float        # 上涨股票占比
    pct_chg_mean: float         # 全市场平均涨跌幅
    limit_up_count: int         # 涨停数
    limit_down_count: int       # 跌停数
    high_turnover_count: int    # 高换手(>5%)股票数
    # 技术因子
    pct_above_ma20: float       # 收盘价>20日均线的股票占比
    volume_price_div: float     # 上涨股均量/下跌股均量
    market_rsi: float           # 市场级RSI（14日）


class FactorEvalResult(TypedDict):
    """单因子/组合因子评估结果。"""
    mean_ic: float
    icir: float
    months: int


class CombineOutput(TypedDict):
    """因子组合脚本输出。"""
    single_factors: dict[str, FactorEvalResult]
    combos: dict[str, FactorEvalResult]
    best_single: str
    best_combo: str
    strong_factors: list[str]


class ICResults(TypedDict):
    """IC测试结果文件格式。"""
    test_date: str
    factors_tested: int
    results: dict[str, FactorEvalResult]


class TsfreshFactor(TypedDict):
    """tsfresh自动挖掘因子注册条目。"""
    feature_name: str           # tsfresh原始特征名
    mining_method: str          # 挖掘方法描述
    computation: str            # 计算方式（人类可读）
    direction: int              # 1=正向, -1=反向
    mean_ic: float
    icir: float
    positive_pct: float
    n_months: int
    n_funds: int
    source: str                 # 数据来源

# ── 关键词JSON校验 ─────────────────────────────────────────────────────────

REQUIRED_DIMENSIONS = ("subsidy", "tax", "bond", "soe", "political", "fake")
REQUIRED_SECTORS = ("新能源", "科技", "消费", "基建", "医药", "金融", "军工")


class SchemaError(Exception):
    """数据格式校验失败。"""
    pass


def validate_keywords(data: dict[str, object]) -> list[str]:
    """校验 signal_keywords.json 格式。返回警告列表，异常抛 SchemaError。"""
    if not isinstance(data, dict):
        raise SchemaError("signal_keywords.json 顶层必须是 dict")

    warnings = []

    # 必须有 _meta
    if "_meta" not in data:
        raise SchemaError("缺少 _meta 字段")
    meta = data["_meta"]
    if not isinstance(meta.get("version"), int):
        raise SchemaError("_meta.version 必须是整数")

    # 必须有6个维度
    for dim in REQUIRED_DIMENSIONS:
        if dim not in data:
            raise SchemaError(f"缺少维度: {dim}")
        if not isinstance(data[dim], list):
            raise SchemaError(f"维度 {dim} 必须是 list")
        if len(data[dim]) == 0:
            raise SchemaError(f"维度 {dim} 不能为空")
        for i, kw in enumerate(data[dim]):
            if not isinstance(kw, str) or not kw.strip():
                raise SchemaError(f"维度 {dim}[{i}] 必须是非空字符串")

    # 重复关键词检查
    all_keywords: dict[str, list[str]] = {}
    for dim in REQUIRED_DIMENSIONS:
        for kw in data[dim]:
            all_keywords.setdefault(kw, []).append(dim)
    for kw, dims in all_keywords.items():
        if len(dims) > 1:
            warnings.append(f"关键词 '{kw}' 在多个维度: {dims}")

    # sectors 校验
    if "sectors" not in data:
        raise SchemaError("缺少 sectors 字段")
    sectors = data["sectors"]
    if not isinstance(sectors, dict):
        raise SchemaError("sectors 必须是 dict")
    for s in REQUIRED_SECTORS:
        if s not in sectors:
            warnings.append(f"缺少行业: {s}")
        elif not isinstance(sectors[s], list):
            raise SchemaError(f"sectors[{s}] 必须是 list")

    # scoring 校验
    scoring = meta.get("scoring", {})
    for key in ("political_weight", "fake_penalty"):
        if key in scoring and not isinstance(scoring[key], (int, float)):
            raise SchemaError(f"_meta.scoring.{key} 必须是数字")

    return warnings


def validate_policy_output(data: dict[str, object]) -> list[str]:
    """校验 policy JSON 输出格式（因子文件+信号文件）。返回警告列表。"""
    if not isinstance(data, dict):
        raise SchemaError("policy output 顶层必须是 dict")

    warnings = []

    # 必须字段
    if "date" not in data:
        raise SchemaError("缺少字段: date")

    # items 校验（信号文件有 items，因子文件没有）
    if "items" in data:
        items = data["items"]
        if not isinstance(items, list):
            raise SchemaError("items 必须是 list")

        valid_classifications = {"confirmed_real", "confirmed_fake", "likely_real", "likely_fake", "gray_zone"}

        for i, item in enumerate(items):
            if not isinstance(item, dict):
                raise SchemaError(f"items[{i}] 必须是 dict")

            for field in ("title", "total_score"):
                if field not in item:
                    raise SchemaError(f"items[{i}] 缺少字段: {field}")

            cls = item.get("classification")
            if cls and cls not in valid_classifications:
                warnings.append(f"items[{i}].classification 未知: {cls}")

            for score_field in ("subsidy_score", "tax_score", "bond_score", "soe_score", "political_score", "fake_score", "total_score"):
                val = item.get(score_field)
                if val is not None and not isinstance(val, (int, float)):
                    raise SchemaError(f"items[{i}].{score_field} 必须是数字, 实际: {type(val)}")

            sectors = item.get("sectors", [])
            if not isinstance(sectors, list):
                raise SchemaError(f"items[{i}].sectors 必须是 list")

    # 因子值校验（平铺格式，date在第一位）
    for field in ("policy_total_score", "policy_real_count", "policy_fake_count"):
        if field in data and not isinstance(data[field], (int, float)):
            raise SchemaError(f"{field} 必须是数字")

    return warnings


def validate_keywords_file(path: str | Path) -> tuple[bool, list[str]]:
    """校验关键词文件。返回 (是否通过, 错误/警告列表)。"""
    import json
    path = Path(path)
    if not path.exists():
        return False, [f"文件不存在: {path}"]

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return False, [f"JSON解析失败: {e}"]

    try:
        warnings = validate_keywords(data)
        return True, warnings
    except SchemaError as e:
        return False, [str(e)]


def validate_policy_file(path: str | Path) -> tuple[bool, list[str]]:
    """校验政策输出文件（因子文件或信号文件）。返回 (是否通过, 错误/警告列表)。"""
    import json
    path = Path(path)
    if not path.exists():
        return False, [f"文件不存在: {path}"]

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return False, [f"JSON解析失败: {e}"]

    try:
        warnings = validate_policy_output(data)
        return True, warnings
    except SchemaError as e:
        return False, [str(e)]


if __name__ == "__main__":
    # 自检
    from core.config import DATA_DIR
    kw_path = Path(__file__).parent.parent / "config" / "signal_keywords.json"
    ok, msgs = validate_keywords_file(kw_path)
    print(f"关键词校验: {'PASS' if ok else 'FAIL'}")
    for m in msgs:
        print(f"  {m}")

    policy_dir = DATA_DIR / "policy"
    for f in sorted(policy_dir.glob("*.json")):
        if f.name == "dynamic_pool.json":
            continue
        ok, msgs = validate_policy_file(f)
        print(f"\n{f.name}: {'PASS' if ok else 'FAIL'}")
        for m in msgs:
            print(f"  {m}")
