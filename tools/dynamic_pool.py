"""动态政策红利池：由政策信号驱动 + 主力资金过滤。

不再依赖静态CSV，而是：
1. 从政策信号提取当前活跃行业
2. 从基金名称/持仓匹配行业
3. 主力资金过滤：排除已被机构拉过的
4. 输出动态基金代码列表

用法：
    python tools/dynamic_pool.py                  # 生成今日动态池
    python tools/dynamic_pool.py --policy-json data/factor/daily/2026-06-28.json  # 指定政策信号
"""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

import json
from typing import TypedDict
import sys
from pathlib import Path

import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR

UNIVERSE_FILE = DATA_DIR / "historical" / "funds_universe.csv"


class SectorEarningsStats(TypedDict):
    """板块业绩统计。"""
    avg_score: float           # 平均LLM评分
    stock_count: int           # 股票数
    positive_count: int        # 利好数
    negative_count: int        # 利空数
    items: list[dict]          # 明细
HOLDING_CACHE = DATA_DIR / "reports" / "fund_holdings.csv"
DAILY_FACTOR_DIR = DATA_DIR / "factor" / "daily"
DYNAMIC_POOL_CACHE = DAILY_FACTOR_DIR / "dynamic_pool.json"
SECTOR_CACHE_FILE = DATA_DIR / "stock_sector_map.json"

# Legacy alias
POLICY_DIR = DAILY_FACTOR_DIR
LEGACY_REPORT_SOURCE = "研报聚合"

# ══════════════════════════════════════════════════════════════════════════════
# 行业关键词（与 policy_mine.py 的 POLICY_SECTOR_MAP 一致）
# ══════════════════════════════════════════════════════════════════════════════

FUND_SECTOR_KEYWORDS: dict[str, tuple[str, ...]] = {
    "新能源": ("新能源", "碳中和", "锂", "电池", "光伏", "风电", "储能", "充电桩", "电动车"),
    "科技": ("半导体", "芯片", "AI", "人工智能", "算力", "云计算", "软件", "数字经济", "互联网", "科技"),
    "消费": ("消费", "零售", "汽车", "家电", "餐饮", "旅游"),
    "基建": ("基建", "铁路", "公路", "水利", "城建"),
    "医药": ("医药", "医疗", "创新药", "疫苗", "生物", "健康"),
    "金融": ("银行", "保险", "券商", "地产", "房地产"),
    "军工": ("军工", "国防", "航天", "航空"),
}

# 股票名称关键词（扩展覆盖）
STOCK_NAME_KEYWORDS: dict[str, tuple[str, ...]] = {
    "新能源": ("锂", "电池", "光伏", "风电", "储能", "新能源", "充电", "电动", "太阳能", "硅"),
    "科技": ("科技", "软件", "芯片", "半导体", "信息", "数据", "智能", "电子", "通信", "光电", "传媒", "文化", "影视", "游戏", "文投"),
    "消费": ("食品", "饮料", "白酒", "乳业", "调味", "餐饮", "零售", "商贸", "百货", "家电", "纺织", "服饰", "家居", "造纸", "三毛", "厨邦", "中炬"),
    "医药": ("医药", "药业", "医疗", "生物", "疫苗", "健康", "制药", "诊断"),
    "金融": ("银行", "证券", "保险", "信托", "期货", "租赁"),
    "基建": ("建筑", "建设", "水泥", "钢铁", "建材", "装饰", "园林", "水利", "公路", "铁路", "重庆钢铁"),
    "军工": ("军工", "航天", "航空", "兵器", "船舶", "电科"),
    "周期": ("煤炭", "有色", "稀土", "铜", "铝", "锌", "黄金", "矿业", "化工", "石化", "石油", "燃气"),
    "物流": ("快递", "物流", "速递", "航运", "港口", "仓储", "运输", "圆通", "中通", "韵达", "顺丰"),
    "农业": ("农业", "畜牧", "养殖", "饲料", "种业", "渔业", "禽", "猪", "鸡", "益生", "牧原", "温氏"),
    "电力": ("电力", "能源", "发电", "供电", "热电", "水电", "火电", "核电", "韶能", "华能", "国电"),
}

# 持仓中的行业标志性股票 → 行业（从基金名+持仓反推，覆盖77只A股）
# 运行时会自动从 holdings 扩展，这里是兜底硬编码
STOCK_SECTOR_MAP: dict[str, str] = {
    # 科技（半导体/AI/数字经济）
    "002371": "科技", "688012": "科技", "688981": "科技", "002049": "科技",
    "000700": "科技", "000981": "科技", "001347": "科技", "002916": "科技",
    "300308": "科技", "300454": "科技", "300502": "科技", "300567": "科技",
    "300604": "科技", "600699": "科技", "600850": "科技", "601138": "科技",
    "603228": "科技", "688037": "科技", "688041": "科技", "688072": "科技",
    "688120": "科技", "688126": "科技", "688256": "科技", "688568": "科技",
    "688596": "科技", "688608": "科技",
    # 新能源
    "300750": "新能源", "002594": "新能源", "300014": "新能源",
    "300274": "新能源", "601012": "新能源", "002028": "新能源",
    "002241": "新能源", "002273": "新能源", "002837": "新能源",
    "002850": "新能源", "002851": "新能源", "600183": "新能源",
    "603296": "新能源", "603501": "新能源", "688498": "新能源",
    "688525": "新能源", "688629": "新能源",
    # 军工
    "600893": "军工", "601989": "军工", "000768": "军工",
    "000733": "军工", "002025": "军工", "002179": "军工",
    "002414": "军工", "300395": "军工", "600378": "军工",
    "600416": "军工", "600482": "军工", "600562": "军工",
    "600862": "军工", "603267": "军工", "603678": "军工",
    "688002": "军工", "688270": "军工", "688281": "军工",
    "688375": "军工",
    # 医药
    "600276": "医药", "300760": "医药", "000538": "医药",
    "001541": "医药", "001672": "医药", "001801": "医药",
    "002044": "医药", "006990": "医药", "300204": "医药",
    "300347": "医药", "300723": "医药", "300759": "医药",
    "603127": "医药", "603259": "医药", "688068": "医药",
    "688114": "医药", "688266": "医药", "688331": "医药",
    # 消费
    "600519": "消费", "000858": "消费", "000651": "消费",
    "000333": "消费", "000725": "消费", "002475": "消费",
}


def _load_sector_cache() -> dict[str, str]:
    """加载本地行业缓存。"""
    if SECTOR_CACHE_FILE.exists():
        try:
            return json.loads(SECTOR_CACHE_FILE.read_text(encoding="utf-8"))
        except Exception as e:
            log.debug("行业缓存读取失败: %s", e)
    return {}


def _save_sector_cache(cache: dict[str, str]) -> None:
    """保存行业缓存。"""
    try:
        SECTOR_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        SECTOR_CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        log.debug("行业缓存写入失败: %s", e)


def _fetch_sector_from_baostock(code: str) -> str | None:
    """从 baostock 获取股票行业分类。"""
    try:
        from tools.data_baostock import get_stock_basic
        df = get_stock_basic(code)
        if df is not None and not df.empty:
            industry = str(df.iloc[0].get("industry", ""))
            if industry and industry != "nan":
                # 映射到主题行业
                return _map_industry_to_sector(industry)
    except Exception as e:
        log.debug("baostock 行业获取失败 %s: %s", code, e)
    return None


def _map_industry_to_sector(industry: str) -> str | None:
    """将证监会/申万行业名映射到主题行业。"""
    mapping = {
        "科技": ("电子", "计算机", "通信", "传媒", "信息技术"),
        "新能源": ("电力设备", "新能源", "汽车"),
        "医药": ("医药生物", "医疗器械", "医疗服务"),
        "消费": ("食品饮料", "商贸零售", "家用电器", "纺织服饰", "轻工制造"),
        "金融": ("银行", "非银金融", "房地产"),
        "基建": ("建筑材料", "建筑装饰", "钢铁", "交通运输"),
        "军工": ("国防军工"),
        "周期": ("有色金属", "煤炭", "石油石化", "基础化工"),
    }
    for sector, keywords in mapping.items():
        if any(k in industry for k in keywords):
            return sector
    return None


def stock_sector_lookup(
    code: str,
    name: str,
    cache: dict[str, str] | None = None,
    use_api: bool = False,
) -> str | None:
    """混合查询股票行业：缓存 → API → 关键词。

    Args:
        code: 6位股票代码
        name: 股票名称
        cache: 外部传入的缓存字典（避免重复读文件）
        use_api: 是否尝试调用 baostock API（慢，需网络）

    Returns:
        行业名或 None
    """
    code = str(code).zfill(6)

    # 1. 本地缓存
    if cache is None:
        cache = _load_sector_cache()
    sector = cache.get(code)
    if sector:
        return sector

    # 2. 硬编码映射
    sector = STOCK_SECTOR_MAP.get(code)
    if sector:
        cache[code] = sector
        return sector

    # 3. API（可选，慢）
    if use_api:
        sector = _fetch_sector_from_baostock(code)
        if sector:
            cache[code] = sector
            _save_sector_cache(cache)
            return sector

    # 4. 关键词 fallback
    for sector, keywords in STOCK_NAME_KEYWORDS.items():
        if any(k in name for k in keywords):
            cache[code] = sector
            return sector

    return None


def build_stock_sector_map(holdings: pd.DataFrame, universe: pd.DataFrame) -> dict[str, str]:
    """从基金名→持仓反推股票行业，扩展 STOCK_SECTOR_MAP。

    基金名已有行业标签 → 其持仓股票大概率属于该行业。
    多数投票决定股票行业。
    """
    fund_sectors = classify_all_funds(universe)
    stock_votes: dict[str, dict[str, int]] = {}  # {stock: {sector: count}}

    for _, row in holdings.iterrows():
        fc = str(row["fund_code"]).zfill(6)
        sc = str(row["stock_code"]).zfill(6)
        sector_tuple = fund_sectors.get(fc)
        sector = sector_tuple[0] if sector_tuple else None
        # 只处理A股（6位数字，0/3/6开头），排除港股（5位）和美股
        if sector and len(sc) == 6 and sc.isdigit() and sc[0] in ("0", "3", "6"):
            stock_votes.setdefault(sc, {})
            stock_votes[sc][sector] = stock_votes[sc].get(sector, 0) + 1

    result = dict(STOCK_SECTOR_MAP)  # 从硬编码开始
    for stock, votes in stock_votes.items():
        if stock not in result and votes:
            result[stock] = max(votes, key=votes.get)
    return result


# ══════════════════════════════════════════════════════════════════════════════
# 1. 基金行业分类
# ══════════════════════════════════════════════════════════════════════════════


def classify_fund_sector(name: str) -> str | None:
    """从基金名称提取行业标签。返回行业名或None。"""
    for sector, keywords in FUND_SECTOR_KEYWORDS.items():
        if any(kw in name for kw in keywords):
            return sector
    return None


def classify_fund_by_holdings(
    fund_code: str,
    holdings: pd.DataFrame,
    sector_map: dict[str, str] | None = None,
) -> str | None:
    """从持仓股票推断基金行业。取持仓中出现最多的行业。

    注意: 持仓数据滞后1-2个月，权重低于名称匹配。
    """
    if sector_map is None:
        sector_map = STOCK_SECTOR_MAP

    fund_h = holdings[holdings["fund_code"] == fund_code]
    if fund_h.empty:
        return None

    sector_counts: dict[str, float] = {}
    for _, row in fund_h.iterrows():
        code = str(row["stock_code"]).zfill(6)
        sector = sector_map.get(code)
        if sector:
            sector_counts[sector] = sector_counts.get(sector, 0) + row["weight_pct"]

    if not sector_counts:
        return None
    return max(sector_counts, key=sector_counts.get)


def classify_all_funds(
    universe: pd.DataFrame,
    holdings: pd.DataFrame | None = None,
    sector_map: dict[str, str] | None = None,
) -> dict[str, tuple[str | None, str]]:
    """对所有基金做行业分类。优先用名称，fallback用持仓。

    Returns:
        {基金代码: (行业, 置信度)}，置信度: "name"=高, "holdings"=低, "none"=无
    """
    result = {}
    for _, row in universe.iterrows():
        code = str(row["code"]).zfill(6)
        name = str(row["name"])
        sector = classify_fund_sector(name)
        if sector is not None:
            result[code] = (sector, "name")
        elif holdings is not None:
            sector = classify_fund_by_holdings(code, holdings, sector_map)
            result[code] = (sector, "holdings" if sector else "none")
        else:
            result[code] = (None, "none")
    return result


# ══════════════════════════════════════════════════════════════════════════════
# 1.5 业绩板块因子
# ══════════════════════════════════════════════════════════════════════════════


def build_sector_earnings(
    target_date: str | None = None,
    lookback_days: int = 30,
    use_api: bool = False,
) -> dict[str, SectorEarningsStats]:
    """从基本面LLM评分聚合板块因子（滚动窗口）。

    Args:
        target_date: YYYY-MM-DD，默认今天，窗口终点
        lookback_days: 向前看多少天（默认30）
        use_api: 是否尝试调用 baostock API（慢）

    Returns:
        {板块: SectorEarningsStats}
    """
    if target_date is None:
        from datetime import date
        target_date = date.today().isoformat()

    from datetime import datetime, timedelta
    end_dt = datetime.strptime(target_date, "%Y-%m-%d")

    llm_dir = DATA_DIR / "factor" / "daily" / "fundamental_llm"
    if not llm_dir.exists():
        return {}

    # 收集窗口内所有日期的 items
    all_items: list[dict] = []
    days_loaded = 0
    for i in range(lookback_days):
        dt = end_dt - timedelta(days=i)
        llm_path = llm_dir / f"{dt.strftime('%Y-%m-%d')}.json"
        if not llm_path.exists():
            continue
        try:
            data = json.loads(llm_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        items = data.get("items", [])
        if items:
            all_items.extend(items)
            days_loaded += 1

    if not all_items:
        log.info("无基本面LLM数据 (%s ~ %s)", (end_dt - timedelta(days=lookback_days-1)).strftime('%Y-%m-%d'), target_date)
        return {}

    log.info("板块业绩: 加载%d天, %d条记录", days_loaded, len(all_items))

    # 加载行业缓存（一次性读取）
    sector_cache = _load_sector_cache()

    # 按板块聚合
    sector_stats: dict[str, dict] = {}
    for it in all_items:
        code = str(it.get("stock_code", "")).zfill(6)
        name = it.get("stock_name", "")
        sector = stock_sector_lookup(code, name, cache=sector_cache, use_api=use_api)
        if not sector:
            continue

        score = it.get("llm_score", 0)
        if sector not in sector_stats:
            sector_stats[sector] = {
                "avg_score": 0.0, "stock_count": 0,
                "positive_count": 0, "negative_count": 0, "items": [],
            }
        stats = sector_stats[sector]
        stats["stock_count"] += 1
        stats["avg_score"] += score
        if score > 0:
            stats["positive_count"] += 1
        elif score < 0:
            stats["negative_count"] += 1
        stats["items"].append({
            "stock_code": code,
            "stock_name": it.get("stock_name", ""),
            "source": it.get("source", ""),
            "llm_score": score,
            "llm_reason": it.get("llm_reason", ""),
        })

    # 计算平均分
    for sector, stats in sector_stats.items():
        if stats["stock_count"] > 0:
            stats["avg_score"] = round(stats["avg_score"] / stats["stock_count"], 2)

    return sector_stats


def filter_sectors_by_earnings(
    sectors: list[str],
    sector_earnings: dict[str, SectorEarningsStats],
    block_threshold: float = -1.0,
    min_reports: int = 5,
) -> list[str]:
    """根据板块业绩过滤掉利空板块。

    Args:
        sectors: 当前活跃行业列表。
        sector_earnings: build_sector_earnings() 输出。
        block_threshold: avg_score 低于此值的板块被排除。
        min_reports: 最低报告数，不足则不过滤（避免小样本误杀）。

    Returns:
        过滤后的行业列表（保持顺序）。
    """
    blocked: list[str] = []
    result: list[str] = []
    for s in sectors:
        stats = sector_earnings.get(s)
        if not stats:
            result.append(s)
            continue
        if stats["stock_count"] < min_reports:
            result.append(s)
            continue
        if stats["avg_score"] < block_threshold:
            blocked.append(f"{s}({stats['avg_score']})")
        else:
            result.append(s)
    if blocked:
        log.info("板块业绩过滤: 排除 %s", ", ".join(blocked))
    return result


# ══════════════════════════════════════════════════════════════════════════════
# 2. 主力资金流向
# ══════════════════════════════════════════════════════════════════════════════


def fetch_main_force_flow(stock_codes: list[str]) -> dict[str, dict]:
    """拉取主力资金流向。用 qstock.stock_money()。

    返回: {code: {"net_inflow_5d": float, "net_inflow_10d": float, ...}}
    """
    import qstock as qs

    result = {}
    failed = 0
    for i, code in enumerate(stock_codes):
        try:
            df = qs.stock_money(code)
            if df is None or df.empty:
                continue
            # 取最新一行（各列名是中文，用位置取）
            latest = df.iloc[-1]
            # qstock.stock_money 返回5列: 1日/3日/5日/10日/20日主力净流入-净额
            rec = {}
            col_count = len(df.columns)
            windows = [(0, "1d"), (1, "3d"), (2, "5d"), (3, "10d"), (4, "20d")]
            for idx, label in windows:
                if idx < col_count:
                    rec[f"net_inflow_{label}"] = _safe_float(latest.iloc[idx])
            result[code] = rec
        except Exception as e:
            log.debug("主力资金获取失败 %s: %s", code, e)
            failed += 1
        if (i + 1) % 20 == 0:
            print(f"  主力资金进度: {i+1}/{len(stock_codes)}, 成功: {len(result)}, 失败: {failed}")

    print(f"  主力资金: {len(result)} 只成功, {failed} 只失败")
    return result


def _safe_float(val) -> float:
    try:
        v = float(val)
        return 0.0 if pd.isna(v) else v
    except (ValueError, TypeError):
        return 0.0


# ══════════════════════════════════════════════════════════════════════════════
# 3. 基金搜索 + 筛选
# ══════════════════════════════════════════════════════════════════════════════


def _get_etf_data() -> pd.DataFrame:
    """获取ETF数据（eastmoney排名 + 新浪成交额），合并缓存。"""
    if not hasattr(_get_etf_data, "_cache"):
        import akshare as ak
        rank = ak.fund_exchange_rank_em()  # 近1月涨幅等
        sina = ak.fund_etf_category_sina(symbol="ETF基金")  # 成交额

        # 统一代码格式
        rank_cols = rank.columns.tolist()
        sina_cols = sina.columns.tolist()
        rank["_code"] = rank[rank_cols[1]].astype(str).str.strip()
        # sina代码带sz/sh前缀，去掉
        sina["_code"] = sina[sina_cols[0]].astype(str).str.replace(r"^(sz|sh)", "", regex=True)
        sina["_turnover"] = pd.to_numeric(sina[sina_cols[-1]], errors="coerce").fillna(0)
        rank["_ret1m"] = pd.to_numeric(rank[rank_cols[8]], errors="coerce").fillna(0)
        rank["_name"] = rank[rank_cols[2]].astype(str)

        merged = rank.merge(sina[["_code", "_turnover"]], on="_code", how="left")
        merged["_turnover"] = merged["_turnover"].fillna(0)
        _get_etf_data._cache = merged
    return _get_etf_data._cache


_EXCLUDE_KEYWORDS = ("恒生", "港股", "纳斯达克", "纳指", "标普", "DAX", "日经", "海外", "全球", "美元", "QDII")


def search_funds_by_sector(
    sector: str,
    top_n: int = 5,
    min_turnover: float = 5_000_000,   # 成交额下限（元），≈500万
    max_return_1m: float = 15.0,        # 近1月涨幅上限（%），防追高
) -> list[str]:
    """按行业关键词搜索A股ETF基金，筛选后返回基金代码列表。

    筛选逻辑：
    1. 名称含行业关键词
    2. 排除港股/海外/QDII
    3. 去重（去掉A/C/D份额，保留第一个）
    4. 成交额 > min_turnover（流动性保障）
    5. 近1月涨幅 < max_return_1m（没被炒过）
    6. 按成交额排序，跳过最大的，取中等偏下（船小好掉头）
    """
    keywords = FUND_SECTOR_KEYWORDS.get(sector, ())
    if not keywords:
        return []

    etf = _get_etf_data()
    pattern = "|".join(keywords)
    matched = etf[etf["_name"].str.contains(pattern, na=False)].copy()
    if matched.empty:
        return []

    # 排除港股/海外
    exclude_mask = matched["_name"].str.contains("|".join(_EXCLUDE_KEYWORDS), na=False)
    matched = matched[~exclude_mask]

    # 去重：去掉A/C/D/E/H/R/Y后缀
    matched["_base"] = matched["_name"].str.replace(r"[A-HR-Y]$", "", regex=True)
    matched = matched.drop_duplicates(subset=["_base"], keep="first")

    # 过滤：成交额 + 涨幅
    filtered = matched[
        (matched["_turnover"] >= min_turnover)
        & (matched["_ret1m"] <= max_return_1m)
    ].copy()

    if filtered.empty:
        # 太严 → 只过滤成交额
        filtered = matched[matched["_turnover"] >= min_turnover].copy()
    if filtered.empty:
        # 还是没有 → 取原始匹配前N
        return matched["_code"].head(top_n).tolist()

    # 按成交额降序，跳过最大的 top_n 只，取中等偏下
    filtered = filtered.sort_values("_turnover", ascending=False)
    if len(filtered) > top_n * 2:
        filtered = filtered.iloc[top_n:]
    return filtered["_code"].head(top_n).tolist()


def search_funds_for_sectors(sectors: list[str], top_n: int = 5) -> list[str]:
    """多个行业 → 每行业筛 top_n 只 → 合并去重。"""
    all_codes: list[str] = []
    for sector in sectors:
        codes = search_funds_by_sector(sector, top_n=top_n)
        print(f"  {sector}: {len(codes)} 只 → {codes[:3]}...")
        all_codes.extend(codes)
    # 去重保序
    seen: set[str] = set()
    result: list[str] = []
    for c in all_codes:
        if c not in seen:
            seen.add(c)
            result.append(c)
    return result


# ══════════════════════════════════════════════════════════════════════════════
# 4. 动态池生成
# ══════════════════════════════════════════════════════════════════════════════


def get_active_sectors_from_policy(policy_json_path: Path | None = None) -> list[str]:
    """从最新政策信号提取活跃行业。

    读取 policy JSON，筛选 confirmed_real/likely_real 的 sectors。
    """
    if policy_json_path is None:
        # 取最新（只匹配日期格式，排除 dynamic_pool.json 等）
        files = sorted(f for f in POLICY_DIR.glob("*.json") if f.stem[0:4].isdigit())
        if not files:
            return []
        policy_json_path = files[-1]

    try:
        data = json.loads(policy_json_path.read_text(encoding="utf-8"))
    except Exception as e:
        log.debug("政策信号加载失败: %s", e)
        return []

    active_sectors: set[str] = set()
    for item in data.get("items", []):
        if item.get("source") == LEGACY_REPORT_SOURCE:
            continue
        cls = item.get("classification", "")
        llm_v = item.get("llm_verdict", "")
        # confirmed_real/likely_real 直接取，gray_zone 需要 LLM 判真政策
        if cls in ("confirmed_real", "likely_real"):
            for s in item.get("sectors", []):
                active_sectors.add(s)
        elif cls == "gray_zone" and llm_v == "真政策":
            for s in item.get("sectors", []):
                active_sectors.add(s)

    return sorted(active_sectors)


def filter_by_main_force(
    fund_codes: list[str],
    holdings: pd.DataFrame,
    main_force: dict[str, dict],
    max_inflow_ratio: float = 0.6,
) -> list[str]:
    """排除主力净流入过大的基金。

    逻辑：基金重仓股中，如果超过 max_inflow_ratio 的股票
    在近5日出现主力净流入 → 说明主力已入场 → 排除。

    反直觉：主力净流入为正 = 主力在买 = 已入场 = 危险
             主力净流入为负 = 主力在卖 = 可能是底 = 机会
    """
    filtered = []
    excluded_count = 0
    no_data_count = 0

    for fund_code in fund_codes:
        fund_h = holdings[holdings["fund_code"] == fund_code]
        if fund_h.empty:
            # 无持仓数据 → 标记但保留（ETF联接/QDII可能无A股持仓）
            no_data_count += 1
            filtered.append(fund_code)
            continue

        total_weight = fund_h["weight_pct"].sum()
        if total_weight < 1e-8:
            no_data_count += 1
            filtered.append(fund_code)
            continue

        inflow_weight = 0.0
        for _, row in fund_h.iterrows():
            code = str(row["stock_code"]).zfill(6)
            if code in main_force:
                net5 = main_force[code].get("net_inflow_5d", 0)
                if net5 > 0:  # 主力净流入为正 = 已入场
                    inflow_weight += row["weight_pct"]

        ratio = inflow_weight / total_weight
        if ratio > max_inflow_ratio:
            excluded_count += 1
        else:
            filtered.append(fund_code)

    print(f"  主力过滤: 排除 {excluded_count} 只, 无持仓 {no_data_count} 只, 保留 {len(filtered)} 只")
    return filtered


def build_dynamic_policy_pool(
    policy_json_path: Path | None = None,
    use_main_force: bool = True,
    main_force_threshold: float = 0.6,
) -> list[str]:
    """动态生成政策红利池。

    步骤：
    1. 从政策信号提取活跃行业
    2. 从基金名称/持仓匹配行业 → 候选池
    3. 主力资金过滤（可选）
    4. 返回动态基金代码列表
    """
    # 加载基金池
    universe = pd.read_csv(UNIVERSE_FILE)
    universe["code6"] = universe["code"].astype(str).str.zfill(6)

    # 加载持仓
    holdings = pd.DataFrame()
    if HOLDING_CACHE.exists():
        holdings = pd.read_csv(HOLDING_CACHE, dtype={"fund_code": str, "stock_code": str})
        holdings["stock_code"] = holdings["stock_code"].str.zfill(6)
        holdings["fund_code"] = holdings["fund_code"].str.zfill(6)

    # 1. 构建股票行业映射（从基金名→持仓反推）
    sector_map = STOCK_SECTOR_MAP
    if not holdings.empty:
        sector_map = build_stock_sector_map(holdings, universe)
        print(f"股票行业映射: {len(sector_map)} 只（硬编码{len(STOCK_SECTOR_MAP)} + 反推{len(sector_map) - len(STOCK_SECTOR_MAP)}）")

    # 2. 活跃行业
    active_sectors = get_active_sectors_from_policy(policy_json_path)
    print(f"活跃行业: {active_sectors or '无（fallback到全部政策基金）'}")

    # 3. 行业匹配（排除QDII/港股/全球基金 — 主力过滤对港股无效）
    fund_sectors = classify_all_funds(universe, holdings if not holdings.empty else None, sector_map)

    # 过滤掉QDII/港股/全球/海外基金
    qdii_keywords = ("QDII", "恒生", "港股", "全球", "海外", "标普", "纳斯达克", "DAX", "美元债")
    def is_a_share_fund(name: str) -> bool:
        return not any(kw in name for kw in qdii_keywords)

    a_share_funds = {
        str(row["code6"]) for _, row in universe.iterrows()
        if is_a_share_fund(str(row["name"]))
    }

    if active_sectors:
        # 有政策信号 → 先从本地universe匹配A股基金
        # fund_sectors[code] = (sector, confidence)，取sector匹配
        candidates = [
            code for code, (sector, conf) in fund_sectors.items()
            if sector in active_sectors and code in a_share_funds
        ]
        # 本地没有 → 从全市场搜索
        if not candidates:
            print(f"  本地universe无匹配A股基金，从全市场搜索...")
            candidates = search_funds_for_sectors(active_sectors, top_n=5)
    else:
        # 无信号 → fallback到原来的静态池（只取A股基金）
        policy_types = ["policy_other", "policy_消费"]
        candidates = universe[
            universe["type"].isin(policy_types) & universe["code6"].isin(a_share_funds)
        ]["code6"].tolist()
        print(f"  无政策信号，fallback到静态池: {len(candidates)} 只")

    print(f"行业匹配候选: {len(candidates)} 只")

    # 3. 主力过滤
    if use_main_force and candidates:
        # 提取候选基金的持仓股票
        if not holdings.empty:
            stock_codes = []
            for fc in candidates:
                fh = holdings[holdings["fund_code"] == fc]
                stock_codes.extend(fh["stock_code"].unique().tolist())
            stock_codes = list(set(stock_codes))
            stock_codes = [c for c in stock_codes if len(c) == 6 and c[0] in ("0", "3", "6")]

            if stock_codes:
                print(f"拉取 {len(stock_codes)} 只股票主力资金...")
                main_force = fetch_main_force_flow(stock_codes)
                candidates = filter_by_main_force(
                    candidates, holdings, main_force, main_force_threshold
                )
        else:
            print("  无持仓数据，跳过主力过滤")

    return candidates


# ══════════════════════════════════════════════════════════════════════════════
# 5. 持久化 + CLI
# ══════════════════════════════════════════════════════════════════════════════


def save_dynamic_pool(codes: list[str], path: Path | None = None) -> Path:
    """保存动态池到JSON。"""
    if path is None:
        path = DYNAMIC_POOL_CACHE
    path.parent.mkdir(parents=True, exist_ok=True)

    data = {
        "generated_at": pd.Timestamp.now().isoformat(),
        "codes": codes,
        "count": len(codes),
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"保存: {len(codes)} 只 -> {path}")
    return path


def load_dynamic_pool(path: Path | None = None) -> list[str] | None:
    """加载动态池。返回None表示无缓存。"""
    if path is None:
        path = DYNAMIC_POOL_CACHE
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data.get("codes")
    except Exception as e:
        log.debug("动态池缓存读取失败: %s", e)
        return None


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--policy-json", type=str, help="指定政策信号JSON路径")
    parser.add_argument("--no-main-force", action="store_true", help="跳过主力过滤")
    parser.add_argument("--threshold", type=float, default=0.6, help="主力入场比例阈值")
    args = parser.parse_args()

    policy_path = Path(args.policy_json) if args.policy_json else None
    codes = build_dynamic_policy_pool(
        policy_json_path=policy_path,
        use_main_force=not args.no_main_force,
        main_force_threshold=args.threshold,
    )

    save_dynamic_pool(codes)

    # 打印详情
    universe = pd.read_csv(UNIVERSE_FILE)
    universe["code6"] = universe["code"].astype(str).str.zfill(6)
    holdings = pd.DataFrame()
    if HOLDING_CACHE.exists():
        holdings = pd.read_csv(HOLDING_CACHE, dtype={"fund_code": str, "stock_code": str})
        holdings["stock_code"] = holdings["stock_code"].str.zfill(6)
        holdings["fund_code"] = holdings["fund_code"].str.zfill(6)

    print(f"\n动态政策红利池 ({len(codes)} 只):")
    for code in codes:
        row = universe[universe["code6"] == code]
        name = row["name"].values[0] if len(row) > 0 else "?"
        typ = row["type"].values[0] if len(row) > 0 else "?"
        sector = classify_fund_sector(name) or classify_fund_by_holdings(code, holdings) or "?"
        n_h = len(holdings[holdings["fund_code"] == code]) if not holdings.empty else 0
        print(f"  {code}  {name:<30s}  [{typ}]  行业={sector}  持仓={n_h}")


if __name__ == "__main__":
    main()
