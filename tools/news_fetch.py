"""研报/新闻三层压缩管道：日提取 → 周汇总 → 月方向。

用法:
    python tools/news_fetch.py daily     # 每日：统一拉取，按信号类型分四类存JSON（0 token）
    python tools/news_fetch.py daily-llm # 每日：规则+Top N LLM分析
    python tools/news_fetch.py weekly    # 每周：7天信号压缩，1次LLM
    python tools/news_fetch.py monthly   # 每月：4周方向合成，1次LLM

信号类型:
    政策信号  CCTV + CLS政策筛选 → data/news/raw/
    机构观点  个股研报评级+EPS   → data/reports/raw_json/
    基本面    业绩报表/预告/公告 → data/news/fundamental/
    情绪面    CLS快讯+微博+百度 → data/news/sentiment/

去重: JSON层(source+title去重) + SQLite层(UNIQUE约束)
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

sys.stdout.reconfigure(encoding="utf-8")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

# ── 路径 ──────────────────────────────────────────────────────────────────────

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR, FUNDS
from core.schemas import (
    STANDARD_SECTORS,
    SignalExtract,
    normalize_confidence,
    normalize_risk_flags,
    normalize_sentiment,
    normalize_sector_impact,
    normalize_sector_list,
)

NEWS_DIR = DATA_DIR / "news"
DAILY_DIR = NEWS_DIR / "daily"
WEEKLY_DIR = NEWS_DIR / "weekly"
MONTHLY_DIR = NEWS_DIR / "monthly"
LLM_FACTORS_DIR = NEWS_DIR / "llm_factors"  # LLM分析因子（结构化，供周/月度提取）


def _resolve_report_provider(provider_name: str | None) -> str:
    if provider_name:
        return provider_name
    from core.llm_provider import PROVIDER

    return PROVIDER

# 按信号类型分目录
RAW_NEWS_DIR = DATA_DIR / "news" / "raw"  # 政策信号: CCTV + CLS政策筛选
POLICY_DIR = RAW_NEWS_DIR                 # Legacy alias
REPORT_DIR = DATA_DIR / "reports" / "raw_json"  # 机构观点: 个股研报评级+EPS
FUNDAMENTAL_DIR = DATA_DIR / "news" / "fundamental"  # 基本面: 业绩报表/预告/公告
SENTIMENT_DIR = DATA_DIR / "news" / "sentiment"  # 情绪面: CLS快讯+微博

# ── 关键词词典 ────────────────────────────────────────────────────────────────

BULLISH_KEYWORDS = (
    "利好", "超预期", "上调", "增持", "买入", "推荐", "强烈推荐",
    "增长", "盈利改善", "业绩翻倍", "景气", "复苏", "放量", "突破",
    "创新高", "资金流入", "北向买入", "主力加仓",
)

BEARISH_KEYWORDS = (
    "利空", "低于预期", "下调", "减持", "卖出", "回避", "暴雷",
    "亏损", "违约", "债务", "处罚", "反垄断", "调查", "造假",
    "退市", "跌停", "资金流出", "北向卖出", "主力减仓",
)

SECTOR_KEYWORDS: dict[str, tuple[str, ...]] = {
    "农林牧渔": ("农业", "种植", "养殖", "畜牧", "饲料", "种子", "农药", "化肥", "猪", "鸡", "水产", "牧原", "温氏", "新希望"),
    "基础化工": ("化工", "化学", "化纤", "塑料", "橡胶", "氟化工", "钛白粉", "MDI", "PVC", "纯碱", "万华", "恒力", "荣盛"),
    "钢铁": ("钢铁", "钢材", "螺纹", "铁矿", "特钢", "粗钢", "宝钢", "鞍钢"),
    "有色金属": ("有色", "铜", "铝", "锌", "镍", "黄金", "白银", "稀土", "锂", "钴", "锡", "钨", "钼", "紫金", "洛阳钼业", "天齐锂业"),
    "电子": ("半导体", "芯片", "集成电路", "面板", "LED", "消费电子", "PCB", "被动元件", "光模块", "光通信", "SiPh", "硅光", "封测", "存储", "DRAM", "NAND", "立讯精密", "歌尔股份", "舜宇光学", "iPhone", "Apple", "chip", "semiconductor"),
    "汽车": ("汽车", "新能源车", "电动车", "充电桩", "智能驾驶", "车联网", "自动驾驶", "ADAS", "电池", "比亚迪", "特斯拉", "蔚来", "小鹏", "理想"),
    "家用电器": ("家电", "空调", "冰箱", "洗衣机", "电视", "小家电", "扫地机器人", "美的", "格力", "海尔"),
    "食品饮料": ("食品", "饮料", "白酒", "啤酒", "乳制品", "调味品", "预制菜", "餐饮", "茅台", "五粮液", "伊利"),
    "纺织服饰": ("纺织", "服装", "服饰", "鞋帽"),
    "轻工制造": ("造纸", "包装", "家具", "文具"),
    "医药生物": ("医药", "生物", "制药", "创新药", "疫苗", "器械", "CXO", "中药", "诊断", "GLP-1", "减肥药", "ADC", "细胞治疗", "恒瑞", "药明", "迈瑞"),
    "公用事业": ("电力", "水务", "燃气", "供暖", "垃圾处理", "核电", "水电", "火电", "长江电力"),
    "交通运输": ("航运", "航空", "快递", "物流", "港口", "铁路", "公路", "集运", "油运", "顺丰", "中远海控"),
    "房地产": ("房地产", "地产", "楼市", "房价", "公积金", "保障房", "住建", "商品房", "二手房", "万科", "保利", "碧桂园"),
    "商贸零售": ("零售", "电商", "超市", "百货", "免税", "消费", "永辉", "苏宁", "京东", "拼多多"),
    "社会服务": ("旅游", "酒店", "餐饮", "教育", "体育", "携程", "美团"),
    "银行": ("银行", "存款", "贷款", "LPR", "降准", "降息", "信贷", "招商银行", "工商银行", "建设银行"),
    "非银金融": ("保险", "证券", "券商", "基金", "信托", "期货", "金融", "中信证券", "东方财富", "中国平安", "earnings", "revenue", "profit", "margin", "growth", "outlook", "upgrade", "downgrade"),
    "建筑材料": ("水泥", "玻璃", "陶瓷", "建材", "海螺水泥"),
    "建筑装饰": ("建筑", "装饰", "装修", "基建", "工程"),
    "电力设备": ("光伏", "风电", "储能", "电池", "逆变器", "变压器", "组件", "硅片", "隆基", "通威", "阳光电源", "宁德时代"),
    "机械设备": ("机械", "工程机械", "自动化", "机器人", "数控", "工业母机", "三一重工", "中联重科"),
    "国防军工": ("军工", "国防", "航天", "导弹", "航空", "武器", "卫星", "雷达", "中航", "航发"),
    "计算机": ("AI", "人工智能", "云计算", "软件", "互联网", "算力", "大数据", "网络安全", "SaaS", "ERP", "信创", "用友", "金蝶", "中际旭创", "新易盛", "GPU", "CPU", "server", "data center"),
    "传媒": ("传媒", "游戏", "影视", "广告", "出版", "IP", "短视频", "腾讯", "网易", "字节"),
    "通信": ("5G", "通信", "光纤", "运营商", "物联网", "光模块", "800G", "1.6T", "数据中心", "IDC", "交换机", "路由器", "scale-up", "scale-out", "中际旭创", "新易盛", "天孚通信", "中兴", "optical", "pluggable", "transceiver"),
    "煤炭": ("煤炭", "焦煤", "焦炭", "动力煤", "中国神华"),
    "石油石化": ("石油", "原油", "石化", "天然气", "炼化", "中石油", "中石化", "中海油"),
    "环保": ("环保", "环境", "污水", "固废", "碳中和", "碳达峰", "CCUS"),
    "美容护理": ("美容", "化妆品", "医美", "护肤", "珀莱雅", "华熙生物"),
}

# ── 每日提取 ──────────────────────────────────────────────────────────────────


def _extract_signals(text: str) -> SignalExtract:
    """从一条新闻/研报中提取结构化信号。"""
    bullish = sum(1 for k in BULLISH_KEYWORDS if k in text)
    bearish = sum(1 for k in BEARISH_KEYWORDS if k in text)
    sentiment = bullish - bearish

    sectors: list[str] = []
    for sector, keywords in SECTOR_KEYWORDS.items():
        if any(k in text for k in keywords):
            sectors.append(sector)

    # 提取股票代码（6位数字）
    import re
    codes = list(set(re.findall(r'[036]\d{5}', text)))

    return SignalExtract(
        sentiment=sentiment,
        bullish_count=bullish,
        bearish_count=bearish,
        sectors=sectors,
        stock_codes=codes,
    )


def fetch_daily_cctv(target_date: date | None = None) -> list[dict[str, object]]:
    """拉取央视新闻（从policy_mine移过来，统一入口）。"""
    import akshare as ak
    if target_date is None:
        target_date = date.today()
    try:
        df = ak.news_cctv(date=target_date.strftime("%Y%m%d"))
        if df is None or df.empty:
            return []
        items = []
        for _, row in df.iterrows():
            title = str(row.get("title", ""))
            content = str(row.get("content", ""))[:300]
            sig = _extract_signals(title + " " + content)
            items.append({
                "source": "央视新闻",
                "date": target_date.isoformat(),
                "title": title[:100],
                "content": content,
                **sig,
            })
        return items
    except Exception as e:
        log.warning("央视新闻失败: %s", e)
        return []


def fetch_daily_cx() -> list[dict[str, object]]:
    """拉取财联社快讯。"""
    import akshare as ak
    try:
        df = ak.stock_news_main_cx()
        items = []
        for _, row in df.iterrows():
            tag = str(row.get("tag", ""))
            summary = str(row.get("summary", ""))
            url = str(row.get("url", ""))
            text = f"{tag} {summary}"
            sig = _extract_signals(text)
            items.append({
                "source": "财联社",
                "tag": tag,
                "title": summary[:100],
                "url": url,
                **sig,
            })
        return items
    except Exception as e:
        log.warning("财联社拉取失败: %s", e)
        return []


def fetch_daily_baidu() -> list[dict[str, object]]:
    """拉取百度经济日历。importance加权情绪分。"""
    import akshare as ak
    try:
        df = ak.news_economic_baidu()
        items = []
        for _, row in df.iterrows():
            event = str(row.iloc[3]) if len(row) > 3 else ""
            importance = int(row.iloc[7]) if len(row) > 7 and pd.notna(row.iloc[7]) else 0
            sig = _extract_signals(event)
            # importance加权：高重要性事件情绪分×2
            if importance >= 3:
                sig["sentiment"] = sig["sentiment"] * 2
            items.append({
                "source": "百度经济",
                "title": event[:100],
                "importance": importance,
                **sig,
            })
        return items
    except Exception as e:
        log.warning("百度经济拉取失败: %s", e)
        return []


def fetch_daily_weibo() -> list[dict[str, object]]:
    """拉取微博舆情。"""
    import akshare as ak
    try:
        df = ak.stock_js_weibo_report()
        items = []
        for _, row in df.iterrows():
            name = str(row.get("name", ""))
            rate = float(row.get("rate", 0))
            items.append({
                "source": "微博舆情",
                "stock_name": name,
                "sentiment_score": round(rate, 3),
                "sentiment": 1 if rate > 0.1 else (-1 if rate < -0.1 else 0),
                "sectors": [],
                "stock_codes": [],
                "bullish_count": 0,
                "bearish_count": 0,
            })
        return items
    except Exception as e:
        log.warning("微博舆情拉取失败: %s", e)
        return []


# ── 财报/公告/业绩预告 ─────────────────────────────────────────────────────


def _safe_float(val) -> float:
    try:
        v = float(val)
        return 0.0 if pd.isna(v) else v
    except (ValueError, TypeError):
        return 0.0


def fetch_daily_yjbb(target_date: date | None = None) -> list[dict[str, object]]:
    """拉取今日业绩报表（stock_yjbb_em）。按最新公告日期过滤。"""
    import akshare as ak
    if target_date is None:
        target_date = date.today()
    try:
        # 尝试最近几个季度，取第一个有数据的
        year = target_date.year
        quarters = [f"{year}0331", f"{year-1}1231", f"{year-1}0930", f"{year-1}0630"]
        # 根据当前月份排除未来季度
        m = target_date.month
        if m <= 4:
            quarters = [f"{year-1}1231", f"{year-1}0930", f"{year-1}0630", f"{year-1}0331"]
        elif m <= 8:
            quarters = [f"{year}0331", f"{year-1}1231", f"{year-1}0930", f"{year-1}0630"]

        df = None
        for q in quarters:
            try:
                df = ak.stock_yjbb_em(date=q)
                if df is not None and not df.empty:
                    break
            except Exception:
                continue
        if df is None or df.empty:
            return []
        # 按公告日期过滤今日
        pub_col = "最新公告日期"
        df[pub_col] = pd.to_datetime(df[pub_col], errors="coerce")
        today_df = df[df[pub_col].dt.date == target_date]
        if today_df.empty:
            return []

        items = []
        for _, row in today_df.iterrows():
            code = str(row.get("股票代码", ""))
            name = str(row.get("股票简称", ""))
            eps = _safe_float(row.get("每股收益"))
            revenue = _safe_float(row.get("营业总收入-营业总收入"))
            rev_yoy = _safe_float(row.get("营业总收入-同比增长"))
            profit = _safe_float(row.get("净利润-净利润"))
            profit_yoy = _safe_float(row.get("净利润-同比增长"))
            roe = _safe_float(row.get("净资产收益率"))
            margin = _safe_float(row.get("销售毛利率"))

            # 量化信号
            sentiment = 0
            if profit_yoy > 30:
                sentiment += 3
            elif profit_yoy > 10:
                sentiment += 1
            elif profit_yoy < -30:
                sentiment -= 3
            elif profit_yoy < -10:
                sentiment -= 1
            if rev_yoy > 20:
                sentiment += 1
            elif rev_yoy < -20:
                sentiment -= 1

            sectors = []
            for s, kw in SECTOR_KEYWORDS.items():
                if any(k in name for k in kw):
                    sectors.append(s)

            items.append({
                "source": "业绩报表",
                "stock_code": code,
                "stock_name": name,
                "eps": round(eps, 4) if eps else 0,
                "revenue": revenue,
                "revenue_yoy": round(rev_yoy, 2) if rev_yoy else 0,
                "net_profit": profit,
                "profit_yoy": round(profit_yoy, 2) if profit_yoy else 0,
                "roe": round(roe, 2) if roe else 0,
                "gross_margin": round(margin, 2) if margin else 0,
                "sentiment": sentiment,
                "bullish_count": max(sentiment, 0),
                "bearish_count": max(-sentiment, 0),
                "sectors": sectors,
                "stock_codes": [code],
            })
        return items
    except Exception as e:
        log.warning("业绩报表拉取失败: %s", e)
        return []


def fetch_daily_yjyg(target_date: date | None = None) -> list[dict[str, object]]:
    """拉取今日业绩预告（stock_yjyg_em）。按公告日期过滤。"""
    import akshare as ak
    if target_date is None:
        target_date = date.today()
    try:
        year = target_date.year
        m = target_date.month
        if m <= 4:
            quarters = [f"{year-1}1231", f"{year-1}0930", f"{year-1}0630", f"{year-1}0331"]
        elif m <= 8:
            quarters = [f"{year}0331", f"{year-1}1231", f"{year-1}0930", f"{year-1}0630"]
        else:
            quarters = [f"{year}0630", f"{year}0331", f"{year-1}1231", f"{year-1}0930"]

        df = None
        for q in quarters:
            try:
                df = ak.stock_yjyg_em(date=q)
                if df is not None and not df.empty:
                    break
            except Exception:
                continue
        if df is None or df.empty:
            return []
        pub_col = "公告日期"
        df[pub_col] = pd.to_datetime(df[pub_col], errors="coerce")
        today_df = df[df[pub_col].dt.date == target_date]
        if today_df.empty:
            return []

        items = []
        for _, row in today_df.iterrows():
            code = str(row.get("股票代码", ""))
            name = str(row.get("股票简称", ""))
            change_desc = str(row.get("业绩变动", ""))
            change_pct = _safe_float(row.get("业绩变动幅度"))
            forecast_val = _safe_float(row.get("预测数值"))
            reason = str(row.get("业绩变动原因", ""))
            pred_type = str(row.get("预告类型", ""))

            sentiment = 0
            if change_pct > 50:
                sentiment += 3
            elif change_pct > 20:
                sentiment += 1
            elif change_pct < -50:
                sentiment -= 3
            elif change_pct < -20:
                sentiment -= 1
            # 预告类型加分
            if any(k in pred_type for k in ("预增", "扭亏", "略增")):
                sentiment += 1
            elif any(k in pred_type for k in ("预减", "首亏", "略减")):
                sentiment -= 1

            sectors = []
            for s, kw in SECTOR_KEYWORDS.items():
                if any(k in name for k in kw):
                    sectors.append(s)

            items.append({
                "source": "业绩预告",
                "stock_code": code,
                "stock_name": name,
                "change_desc": change_desc[:100],
                "change_pct": round(change_pct, 2) if change_pct else 0,
                "forecast_value": forecast_val,
                "reason": reason[:100],
                "pred_type": pred_type,
                "sentiment": sentiment,
                "bullish_count": max(sentiment, 0),
                "bearish_count": max(-sentiment, 0),
                "sectors": sectors,
                "stock_codes": [code],
            })
        return items
    except Exception as e:
        log.warning("业绩预告拉取失败: %s", e)
        return []


def _extract_notice_signals(title: str, notice_type: str) -> dict[str, object]:
    """公告专用信号提取：规则+上下文感知。"""
    import re

    text = f"{title} {notice_type}"

    # ── 1. 过滤中性公告类型 ──────────────────────────────────────────
    NEUTRAL_TYPES = {
        "调研活动", "保荐/核查意见", "募集资金使用情况报告", "法律意见书",
        "审计报告", "辅导工作总结报告", "创业板IPO审计报告申报稿",
        "科创板发行上市审计报告", "回复问询函公告", "管理办法/制度",
        "询价转让核查报告/意见", "会计师事务所问询函回复公告",
    }
    if notice_type in NEUTRAL_TYPES:
        return {
            "sentiment": 0,
            "bullish_count": 0,
            "bearish_count": 0,
            "sectors": [],
            "stock_codes": [],
            "filtered": True,
        }

    # ── 2. 公告类型加分 ──────────────────────────────────────────────
    type_score = 0
    if notice_type in ("分配方案实施", "分配方案调整"):
        type_score = 1
    elif notice_type == "回购报告书":
        type_score = 1
    elif notice_type == "获得补贴（资助）":
        type_score = 1

    # ── 3. 负向模式修正（上下文感知）────────────────────────────────
    # "减持终止" / "减持计划终止" → 利好
    # "增持终止" / "增持计划终止" → 利空
    bullish_patterns = [
        r"减持.*终止", r"减持计划.*终止", r"终止.*减持",
        r"分红", r"派息", r"送股", r"转增", r"增持(?!.*终止)", r"回购",
        r"中标", r"合同", r"业绩预增", r"扭亏", r"盈利", r"净利润增长",
        r"获批", r"补贴", r"战略合作", r"突破", r"创新高", r"产能扩张",
    ]
    bearish_patterns = [
        r"增持.*终止", r"增持计划.*终止", r"终止.*增持",
        r"(?<!终止.*)(减持(?!.*终止))", r"诉讼", r"仲裁", r"处罚", r"退市",
        r"ST", r"\*ST", r"业绩预减", r"首亏", r"亏损", r"违规", r"立案",
        r"调查", r"担保", r"质押", r"冻结", r"债务", r"逾期", r"减值",
        r"商誉减值", r"资产减值", r"计提",
    ]

    bullish = sum(1 for p in bullish_patterns if re.search(p, text))
    bearish = sum(1 for p in bearish_patterns if re.search(p, text))
    sentiment = bullish - bearish + type_score

    # ── 4. 板块匹配 ──────────────────────────────────────────────────
    sectors: list[str] = []
    for sector, keywords in SECTOR_KEYWORDS.items():
        if any(k in text for k in keywords):
            sectors.append(sector)

    codes = list(set(re.findall(r'[036]\d{5}', text)))

    return {
        "sentiment": sentiment,
        "bullish_count": bullish,
        "bearish_count": bearish,
        "sectors": sectors,
        "stock_codes": codes,
        "filtered": False,
    }


def fetch_daily_notices(target_date: date | None = None) -> list[dict[str, object]]:
    """拉取今日公司公告（stock_notice_report），筛选财报/业绩相关。"""
    import akshare as ak
    if target_date is None:
        target_date = date.today()
    try:
        df = ak.stock_notice_report(symbol="全部", date=target_date.strftime("%Y%m%d"))
        if df is None or df.empty:
            return []

        # 只保留财报/业绩/财务相关公告
        fin_keywords = ("年报", "季报", "半年报", "业绩", "财务", "盈利", "亏损",
                        "分红", "派息", "送股", "转增", "利润分配", "审计报告",
                        "增持", "回购", "减持", "诉讼", "处罚", "担保", "质押")
        title_col = "公告标题"
        type_col = "公告类型"
        mask = df[title_col].str.contains("|".join(fin_keywords), na=False) | \
               df[type_col].str.contains("财务|业绩|报告", na=False)
        fin_df = df[mask]
        if fin_df.empty:
            return []

        items = []
        for _, row in fin_df.iterrows():
            title = str(row.get(title_col, ""))
            notice_type = str(row.get(type_col, ""))
            code = str(row.get("代码", ""))
            name = str(row.get("名称", ""))
            url = str(row.get("网址", ""))

            sig = _extract_notice_signals(title, notice_type)
            items.append({
                "source": "公司公告",
                "stock_code": code,
                "stock_name": name,
                "title": title[:120],
                "notice_type": notice_type,
                "url": url,
                **sig,
            })
        return items
    except Exception as e:
        log.warning("公告拉取失败: %s", e)
        return []


def _get_fund_holdings_codes() -> list[str]:
    """自动获取持仓基金的重仓股代码列表（A股）。

    优先级：
    1. 动态政策红利池的持仓股票
    2. FUNDS 列表的重仓股
    3. 社保重仓兜底
    """
    import akshare as ak
    codes: list[str] = []

    # 1. 动态政策红利池 → 持仓股票
    pool_path = DATA_DIR / "policy" / "dynamic_pool.json"
    holdings_path = DATA_DIR / "reports" / "fund_holdings.csv"
    if pool_path.exists() and holdings_path.exists():
        try:
            pool = json.loads(pool_path.read_text(encoding="utf-8"))
            pool_codes = [str(c).zfill(6) for c in pool.get("codes", [])]
            if pool_codes:
                holdings = pd.read_csv(holdings_path, dtype={"fund_code": str, "stock_code": str})
                holdings["fund_code"] = holdings["fund_code"].str.zfill(6)
                holdings["stock_code"] = holdings["stock_code"].str.zfill(6)
                pool_holdings = holdings[holdings["fund_code"].isin(pool_codes)]
                for raw in pool_holdings["stock_code"].unique():
                    c = str(raw).strip()
                    if len(c) == 6 and c[0] in "036" and c not in codes:
                        codes.append(c)
                log.info(f"  动态政策红利池: {len(pool_codes)}只基金 → {len(codes)}只A股")
        except Exception as e:
            log.warning("动态池加载失败: %s", e)

    # 2. FUNDS 列表重仓股
    for fund in FUNDS:
        fund_code = str(fund["code"])
        try:
            df = ak.fund_portfolio_hold_em(symbol=fund_code, date=str(date.today().year))
            if df is None or df.empty:
                continue
            col = df.columns[1]
            for raw in df[col].dropna().tolist():
                c = str(raw).strip()
                if len(c) == 6 and c[0] in "036" and c not in codes:
                    codes.append(c)
        except Exception as e:
            log.debug("基金%s重仓股拉取失败: %s", fund_code, e)

    # 3. 社保重仓兜底
    if len(codes) < 10:
        try:
            from core.data_fetcher import fetch_ssf_stock_list
            ssf = fetch_ssf_stock_list()
            if ssf is not None and not ssf.empty:
                code_col = ssf.columns[1] if len(ssf.columns) > 1 else ssf.columns[0]
                for raw in ssf.nlargest(30, "持股市值")[code_col].dropna().tolist():
                    c = str(raw).strip()
                    if len(c) == 6 and c[0] in "036" and c not in codes:
                        codes.append(c)
        except Exception as e:
            log.debug("社保持仓拉取失败: %s", e)
    return codes[:30]


def fetch_daily_reports(stock_codes: list[str] | None = None, max_per_stock: int = 300) -> list[dict[str, object]]:
    """拉取个股研报。优先取有盈利预测+最近发布的权威报告。"""
    if not stock_codes:
        stock_codes = _get_fund_holdings_codes()
    if not stock_codes:
        log.warning("无重仓股代码，跳过研报拉取")
        return []
    import akshare as ak
    items = []
    for code in stock_codes:
        try:
            df = ak.stock_research_report_em(symbol=code)
            if df is None or df.empty:
                continue
            # 标记有盈利预测的行（EPS列 index=7）
            df["_has_forecast"] = df.iloc[:, 7].notna().astype(int)
            # 排序：有预测优先，再按日期倒序
            df = df.sort_values(["_has_forecast", df.columns[14]], ascending=[False, False])
            recent = df.head(max_per_stock)
            for _, row in recent.iterrows():
                title = str(row.iloc[3])
                rating = str(row.iloc[4])
                broker = str(row.iloc[5])
                pub_date = str(row.iloc[14])
                pdf_url = str(row.iloc[15])
                eps = float(row.iloc[7]) if pd.notna(row.iloc[7]) else 0
                pe = float(row.iloc[8]) if pd.notna(row.iloc[8]) else 0
                sig = _extract_signals(title)
                # 评级信号加分
                if any(k in rating for k in ("买入", "强烈推荐", "增持")):
                    sig["sentiment"] = int(sig.get("sentiment", 0)) + 2
                elif any(k in rating for k in ("减持", "卖出")):
                    sig["sentiment"] = int(sig.get("sentiment", 0)) - 2
                # 有EPS预测额外加分
                if eps > 0:
                    sig["sentiment"] = int(sig.get("sentiment", 0)) + 1
                items.append({
                    "source": "个股研报",
                    "stock_code": code,
                    "title": title[:120],
                    "rating": rating,
                    "broker": broker,
                    "date": pub_date,
                    "pdf_url": pdf_url,
                    "eps": eps,
                    "pe": pe,
                    **sig,
                })
            log.info(f"    {code}: 拉取{len(recent)}条(有预测{recent['_has_forecast'].sum()}条)")
        except Exception as e:
            log.info(f"    {code}: 失败 {e}")
    return items


def _aggregate_daily(items: list[dict[str, object]]) -> dict[str, object]:
    """将一天的信号聚合成汇总。"""
    total_sentiment = sum(it.get("sentiment", 0) for it in items)
    sector_scores: dict[str, int] = {}
    stock_mentions: dict[str, int] = {}
    bullish_total = 0
    bearish_total = 0

    for it in items:
        bullish_total += it.get("bullish_count", 0)
        bearish_total += it.get("bearish_count", 0)
        for s in it.get("sectors", []):
            sector_scores[s] = sector_scores.get(s, 0) + it.get("sentiment", 0)
        for c in it.get("stock_codes", []):
            stock_mentions[c] = stock_mentions.get(c, 0) + 1
        # 微博情绪单独计入
        if it.get("source") == "微博舆情" and "sentiment_score" in it:
            score = it["sentiment_score"]
            if score > 0.1:
                sector_scores.setdefault("科技", 0)  # 微博多是科技股
            stock_name = it.get("stock_name", "")
            if stock_name:
                stock_mentions[stock_name] = stock_mentions.get(stock_name, 0) + 1

    # 研报评级统计 + 个股研报热股
    report_ratings: dict[str, int] = {}
    report_stocks: dict[str, int] = {}
    for it in items:
        if it.get("source") == "个股研报":
            r = it.get("rating", "未知")
            report_ratings[r] = report_ratings.get(r, 0) + 1
            sc = it.get("stock_code", "")
            if sc:
                report_stocks[sc] = report_stocks.get(sc, 0) + 1
    # 评级摘要：买入/增持=看多, 减持/卖出=看空
    bull_reports = sum(v for k, v in report_ratings.items() if any(r in k for r in ("买入", "增持", "推荐")))
    bear_reports = sum(v for k, v in report_ratings.items() if any(r in k for r in ("减持", "卖出", "回避")))
    bullish_total += bull_reports
    bearish_total += bear_reports

    # 排序
    top_sectors = sorted(sector_scores.items(), key=lambda x: -x[1])[:5]
    top_stocks = sorted(stock_mentions.items(), key=lambda x: -x[1])[:10]
    top_report_stocks = sorted(report_stocks.items(), key=lambda x: -x[1])[:10]

    return {
        "total_sentiment": total_sentiment,
        "bullish_total": bullish_total,
        "bearish_total": bearish_total,
        "item_count": len(items),
        "top_sectors": dict(top_sectors),
        "top_stocks": dict(top_stocks),
        "report_ratings": report_ratings,
        "report_count": sum(report_ratings.values()),
        "report_stocks": dict(top_report_stocks),
    }


def _dedup_items(items: list[dict[str, object]]) -> list[dict[str, object]]:
    """按(source, title)去重。"""
    seen: set[str] = set()
    result: list[dict[str, object]] = []
    for it in items:
        key = f"{it.get('source', '')}|{it.get('title', '')}"
        if key not in seen:
            seen.add(key)
            result.append(it)
    return result


def _tag_processing(items: list[dict[str, object]], pipeline: str, steps: list[str]) -> None:
    """给每条item打上处理链路标签。"""
    now = datetime.now().isoformat()
    for it in items:
        proc_log = it.setdefault("processing_log", [])
        proc_log.append({
            "pipeline": pipeline,
            "steps": steps,
            "at": now,
        })


def _write_signal_json(directory: Path, today: str, category: str, items: list[dict[str, object]]) -> None:
    """写入按信号类型分的JSON文件。date在第一位，无元数据。"""
    directory.mkdir(parents=True, exist_ok=True)
    out_path = directory / f"{today}.json"
    result: dict[str, object] = {
        "date": today,
        "category": category,
        "item_count": len(items),
    }
    for it in items:
        result.setdefault("items", []).append(it)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


def run_daily(stock_codes: list[str] | None = None) -> None:
    """每日提取：统一拉取 → 按信号类型分四类 → 去重 → 存JSON+SQLite。"""
    DAILY_DIR.mkdir(parents=True, exist_ok=True)
    for d in (POLICY_DIR, REPORT_DIR, FUNDAMENTAL_DIR, SENTIMENT_DIR):
        d.mkdir(parents=True, exist_ok=True)

    today = date.today().isoformat()
    log.info(f"[daily] 拉取 {today} 新闻/研报...")

    # ── 统一拉取（每个源只拉一次）─────────────────────────────────────
    log.info("  央视新闻...")
    cctv_items = fetch_daily_cctv()

    log.info("  财联社快讯...")
    cx_items = fetch_daily_cx()

    log.info("  百度经济日历...")
    baidu_items = fetch_daily_baidu()

    log.info("  微博舆情...")
    weibo_items = fetch_daily_weibo()

    effective_codes = stock_codes or _get_fund_holdings_codes()
    report_items: list[dict[str, object]] = []
    if effective_codes:
        log.info("  个股研报 (%d 只)...", len(effective_codes))
        report_items = fetch_daily_reports(effective_codes)
    else:
        log.info("  个股研报: 无持仓数据，跳过")

    log.info("  业绩报表...")
    yjbb_items = fetch_daily_yjbb()
    log.info("  业绩预告...")
    yjyg_items = fetch_daily_yjyg()
    log.info("  公司公告...")
    notice_items = fetch_daily_notices()

    # ── 按信号类型分组 ──────────────────────────────────────────────
    # 政策信号: CCTV + CLS政策粗筛
    粗筛词 = ("政策", "补贴", "减税", "专项债", "国债", "国资", "央企",
              "国务院", "财政部", "发改委", "央行", "扶持", "优惠", "减免", "拨款",
              "审议通过", "印发", "部署", "会议")
    cx_policy = [it for it in cx_items if any(k in it.get("title", "") for k in 粗筛词)]
    policy_items = _dedup_items(cctv_items + cx_policy)

    # 机构观点: 个股研报
    report_items = _dedup_items(report_items)

    # 基本面: 业绩报表/预告/公告
    fundamental_items = _dedup_items(yjbb_items + yjyg_items + notice_items)

    # 情绪面: CLS非政策快讯 + 百度 + 微博
    cx_sentiment = [it for it in cx_items if not any(k in it.get("title", "") for k in 粗筛词)]
    sentiment_items = _dedup_items(cx_sentiment + baidu_items + weibo_items)

    # ── 标记处理链路 ──────────────────────────────────────────────
    _tag_processing(policy_items, "news_fetch.daily", ["fetch_cctv", "fetch_cls_policy", "keyword_dedup"])
    _tag_processing(report_items, "news_fetch.daily", ["fetch_reports", "rating_score", "dedup"])
    _tag_processing(fundamental_items, "news_fetch.daily", ["fetch_yjbb", "fetch_yjyg", "fetch_notices", "dedup"])
    _tag_processing(sentiment_items, "news_fetch.daily", ["fetch_cls_sentiment", "fetch_baidu", "fetch_weibo", "dedup"])

    # ── 写JSON（按信号类型分文件）────────────────────────────────────
    _write_signal_json(POLICY_DIR, today, "政策信号", policy_items)
    _write_signal_json(REPORT_DIR, today, "机构观点", report_items)
    _write_signal_json(FUNDAMENTAL_DIR, today, "基本面", fundamental_items)
    _write_signal_json(SENTIMENT_DIR, today, "情绪面", sentiment_items)

    # 合并日报 — date在第一位，因子值平铺
    all_items = policy_items + report_items + fundamental_items + sentiment_items
    agg = _aggregate_daily(all_items)
    out_path = DAILY_DIR / f"{today}.json"
    result: dict[str, object] = {"date": today}
    result.update(agg)
    result["signal_政策信号"] = len(policy_items)
    result["signal_机构观点"] = len(report_items)
    result["signal_基本面"] = len(fundamental_items)
    result["signal_情绪面"] = len(sentiment_items)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    # 写 SQLite（UNIQUE约束自动去重）
    for it in all_items:
        it["news_date"] = today
    from core.db import insert_news_batch
    db_count = insert_news_batch(all_items)

    # ── 打印摘要 ──────────────────────────────────────────────────
    log.info(f"\n  [OK] 总计{len(all_items)}条 (DB新增{db_count}) -> {out_path}")
    log.info(f"  政策信号: {len(policy_items)}条 (CCTV{len(cctv_items)} + CLS筛选{len(cx_policy)})")
    log.info(f"  机构观点: {len(report_items)}条")
    log.info(f"  基本面: {len(fundamental_items)}条 (报表{len(yjbb_items)} 预告{len(yjyg_items)} 公告{len(notice_items)})")
    log.info(f"  情绪面: {len(sentiment_items)}条 (CLS{len(cx_sentiment)} 百度{len(baidu_items)} 微博{len(weibo_items)})")
    if agg["top_sectors"]:
        log.info(f"  板块: {', '.join(f'{k}({v:+d})' for k, v in agg['top_sectors'].items())}")
    if agg["report_ratings"]:
        log.info(f"  研报评级: {agg['report_ratings']}")

    # 财报统计
    if fundamental_items:
        yjbb = [it for it in fundamental_items if it["source"] == "业绩报表"]
        highlights = sorted(
            [it for it in yjbb if it.get("profit_yoy", 0) > 20],
            key=lambda x: x.get("profit_yoy", 0), reverse=True
        )[:5]
        if highlights:
            log.info(f"  净利润增长Top: {', '.join(f'{it['stock_name']}({it['profit_yoy']:+.0f}%)' for it in highlights)}")
        warns = sorted(
            [it for it in yjbb if it.get("profit_yoy", 0) < -20],
            key=lambda x: x.get("profit_yoy", 0)
        )[:5]
        if warns:
            log.info(f"  净利润下降Top: {', '.join(f'{it['stock_name']}({it['profit_yoy']:+.0f}%)' for it in warns)}")


# ── LLM 每日分析 ─────────────────────────────────────────────────────────────


def _item_to_text(item: dict) -> str:
    """将一条item转为LLM可读的文本摘要。"""
    src = item.get("source", "")
    parts = [f"[{src}]"]

    if item.get("stock_name"):
        parts.append(f"股票:{item['stock_name']}")
    if item.get("stock_code"):
        parts.append(f"代码:{item['stock_code']}")
    if item.get("title"):
        parts.append(f"标题:{item['title'][:80]}")
    if item.get("rating"):
        parts.append(f"评级:{item['rating']}")
    if item.get("broker"):
        parts.append(f"券商:{item['broker']}")

    # 财报指标
    if item.get("profit_yoy"):
        parts.append(f"净利润同比:{item['profit_yoy']:+.1f}%")
    if item.get("revenue_yoy"):
        parts.append(f"营收同比:{item['revenue_yoy']:+.1f}%")
    if item.get("roe"):
        parts.append(f"ROE:{item['roe']:.1f}%")
    if item.get("eps"):
        parts.append(f"EPS:{item['eps']}")
    if item.get("change_pct"):
        parts.append(f"变动幅度:{item['change_pct']:+.1f}%")
    if item.get("pred_type"):
        parts.append(f"预告类型:{item['pred_type']}")
    if item.get("reason"):
        parts.append(f"原因:{item['reason'][:60]}")

    # 规则信号
    if item.get("sentiment"):
        parts.append(f"规则情绪:{item['sentiment']:+d}")
    if item.get("sectors"):
        parts.append(f"板块:{','.join(item['sectors'])}")

    return " | ".join(parts)


def llm_extract_item(item: dict, provider_name: str | None = None) -> dict[str, object]:
    """单条研报/财报的LLM结构化分析。返回分析字典。"""
    from core.llm_provider import get_provider

    text = _item_to_text(item)

    system = "你是A股量化分析师。根据输入信息，输出JSON格式分析。只输出JSON，不要解释。"
    sectors = "、".join(STANDARD_SECTORS)
    user = f"""分析以下条目，输出JSON。
sector_impact的key必须从[{sectors}]中选，value是利好/利空/中性。
如果条目中有明确板块关键词则直接用；如果没有，根据公司名/业务/行业推断，只填你有把握的。完全无法判断则sector_impact为{{}}。

示例: {{"sentiment":"看多","confidence":0.8,"key_points":"...","risk_flags":[],"sector_impact":{{"科技":"利好"}}}}

条目: {text}"""

    try:
        from core.llm_provider import get_model
        provider = get_provider(provider_name)
        resp = provider.chat(system=system, user=user, model=get_model(provider_name), temperature=0.05, top_p=0.1)

        # 提取JSON（支持markdown代码块和嵌套{}）
        import re
        # 先试markdown代码块
        m = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', resp, re.DOTALL)
        if not m:
            # 再试裸JSON（贪婪匹配最外层{}）
            m = re.search(r'(\{.*\})', resp, re.DOTALL)
        if m:
            result = json.loads(m.group(1))
            if not isinstance(result, dict):
                raise ValueError("LLM result must be an object")
            sector_impact = normalize_sector_impact(result.get("sector_impact", {}))
            # LLM没给板块时，用规则匹配的sectors兜底
            fallback_sectors = normalize_sector_list(item.get("sectors", []))
            if not sector_impact and fallback_sectors:
                sentiment_value = item.get("sentiment", 0)
                direction = "利好" if isinstance(sentiment_value, (int, float)) and sentiment_value > 0 else (
                    "利空" if isinstance(sentiment_value, (int, float)) and sentiment_value < 0 else "中性"
                )
                sector_impact = {s: direction for s in fallback_sectors}
            return {
                "sentiment": normalize_sentiment(result.get("sentiment")),
                "confidence": normalize_confidence(result.get("confidence", result.get("score", 0.5))),
                "key_points": str(result.get("key_points", ""))[:100],
                "risk_flags": normalize_risk_flags(result.get("risk_flags", [])),
                "sector_impact": sector_impact,
            }
    except Exception as e:
        log.warning("LLM分析失败: %s", e)

    return {"sentiment": "中性", "confidence": 0, "key_points": "分析失败", "risk_flags": [], "sector_impact": {}}


def _select_top_items(items: list[dict[str, object]], top_n: int = 20) -> list[dict[str, object]]:
    """选取需要LLM分析的Top N条目。"""
    by_source: dict[str, list[dict[str, object]]] = {}
    for it in items:
        src = it.get("source", "")
        by_source.setdefault(src, []).append(it)

    selected: list[dict[str, object]] = []

    # 个股研报: 按sentiment绝对值取top 10
    reports = by_source.get("个股研报", [])
    reports.sort(key=lambda x: abs(x.get("sentiment", 0)), reverse=True)
    selected.extend(reports[:10])

    # 业绩报表/预告: 全部
    selected.extend(by_source.get("业绩报表", []))
    selected.extend(by_source.get("业绩预告", []))

    # 公司公告: 全部
    selected.extend(by_source.get("公司公告", []))

    # 财联社: 按sentiment绝对值取top 5
    cx = by_source.get("财联社", [])
    cx.sort(key=lambda x: abs(x.get("sentiment", 0)), reverse=True)
    selected.extend(cx[:5])

    # 去重（按title+stock_code）
    seen: set[str] = set()
    result: list[dict[str, object]] = []
    for it in selected:
        key = f"{it.get('title','')}{it.get('stock_code','')}"
        if key not in seen:
            seen.add(key)
            result.append(it)

    return result[:top_n]


def _save_llm_factors(dt: str, top_items: list[dict[str, object]]) -> None:
    """将LLM分析结果保存为结构化因子文件，供周/月度提取。"""
    LLM_FACTORS_DIR.mkdir(parents=True, exist_ok=True)

    sector_impact: dict[str, list[str]] = {}
    risk_flags: list[str] = []
    llm_items: list[dict[str, object]] = []

    for it in top_items:
        a = it.get("llm_analysis", {})
        if not isinstance(a, dict) or not a:
            continue
        name = it.get("stock_name", "") or it.get("title", "")[:40]
        source = it.get("source", "")
        sentiment = normalize_sentiment(a.get("sentiment"))
        confidence = normalize_confidence(a.get("confidence", a.get("score", 0)))
        key_points = str(a.get("key_points", ""))[:100]
        risks = normalize_risk_flags(a.get("risk_flags", []))
        sectors = normalize_sector_impact(a.get("sector_impact", {}))

        risk_flags.extend(risks)
        for sector, impact in sectors.items():
            sector_impact.setdefault(sector, []).append(impact)

        llm_items.append({
            "name": name,
            "source": source,
            "sentiment": sentiment,
            "confidence": confidence,
            "key_points": key_points,
            "risk_flags": risks,
            "sector_impact": sectors,
        })

    # 板块汇总
    sector_score: dict[str, float] = {}
    for sector, impacts in sector_impact.items():
        bull = sum(1 for i in impacts if "利好" in i)
        bear = sum(1 for i in impacts if "利空" in i)
        sector_score[sector] = round((bull - bear) / max(len(impacts), 1), 3)

    # 情绪汇总
    sentiments = {"看多": 0, "看空": 0, "中性": 0}
    for it in llm_items:
        s = it["sentiment"]
        sentiments[s] = sentiments.get(s, 0) + 1

    result = {
        "date": dt,
        "item_count": len(llm_items),
        "sentiment_distribution": sentiments,
        "sector_score": dict(sorted(sector_score.items(), key=lambda x: -x[1])),
        "sector_detail": {k: v for k, v in sector_impact.items()},
        "risk_flags": list(dict.fromkeys(risk_flags)),
        "items": llm_items,
    }

    out_path = LLM_FACTORS_DIR / f"{dt}.json"
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def _load_daily_llm_factors(dt: str) -> dict[str, object] | None:
    """加载某天的LLM因子文件。"""
    p = LLM_FACTORS_DIR / f"{dt}.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text("utf-8"))
    except Exception as e:
        log.debug("LLM因子文件加载失败 %s: %s", dt, e)
        return None


def run_daily_with_llm(stock_codes: list[str] | None = None, top_n: int = 20) -> None:
    """每日：统一拉取 → 按信号类型分四类 → Top N做LLM分析。"""
    DAILY_DIR.mkdir(parents=True, exist_ok=True)
    today = date.today().isoformat()
    out_path = DAILY_DIR / f"{today}.json"

    # 先跑统一拉取（复用run_daily逻辑）
    log.info("[daily-llm] 拉取 %s 新闻/研报/财报...", today)

    all_items: list[dict[str, object]] = []

    log.info("  央视新闻...")
    cctv_items = fetch_daily_cctv()
    all_items.extend(cctv_items)

    log.info("  财联社快讯...")
    cx_items = fetch_daily_cx()
    all_items.extend(cx_items)

    log.info("  百度经济日历...")
    all_items.extend(fetch_daily_baidu())

    log.info("  微博舆情...")
    all_items.extend(fetch_daily_weibo())

    effective_codes = stock_codes or _get_fund_holdings_codes()
    if effective_codes:
        log.info("  个股研报 (%d 只)...", len(effective_codes))
        all_items.extend(fetch_daily_reports(effective_codes))
    else:
        log.info("  个股研报: 无持仓数据，跳过")

    log.info("  业绩报表...")
    all_items.extend(fetch_daily_yjbb())
    log.info("  业绩预告...")
    all_items.extend(fetch_daily_yjyg())
    log.info("  公司公告...")
    all_items.extend(fetch_daily_notices())

    # 去重
    all_items = _dedup_items(all_items)

    # 规则聚合
    agg = _aggregate_daily(all_items)

    # 选取Top N做LLM分析
    top_items = _select_top_items(all_items, top_n)
    log.info("\n  LLM分析 Top %d 条 (gemma4, temp=0.05, top_p=0.1)...", len(top_items))

    llm_count = 0
    now = datetime.now().isoformat()
    for i, item in enumerate(top_items):
        analysis = llm_extract_item(item)
        item["llm_analysis"] = analysis
        proc_log = item.setdefault("processing_log", [])
        proc_log.append({"pipeline": "news_fetch.daily-llm", "steps": ["llm_extract_item"], "at": now})
        llm_count += 1
        label = item.get("stock_name", "") or item.get("title", "")[:20]
        log.info("    [%d/%d] %s: %s (conf=%.1f) %s",
                 i + 1, len(top_items), label,
                 analysis["sentiment"], analysis["confidence"],
                 analysis["key_points"][:30])

    # 写JSON — date第一位，值平铺，无嵌套/元数据
    result: dict[str, object] = {"date": today}
    for k, v in agg.items():
        if k == "top_sectors":
            result["top_sectors"] = "|".join(s for s, _ in sorted(v.items(), key=lambda x: -x[1])[:5])
        elif k == "top_stocks":
            result["top_stocks"] = "|".join(s for s, _ in sorted(v.items(), key=lambda x: -x[1])[:10])
        elif k == "report_ratings":
            for rk, rv in v.items():
                result[f"rating_{rk}"] = rv
        elif k == "report_stocks":
            result["hot_report_stocks"] = "|".join(s for s, _ in sorted(v.items(), key=lambda x: -x[1])[:10])
        else:
            result[k] = v
    result["item_count"] = len(all_items)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    # 保存LLM因子（供周/月度提取）
    if top_items:
        _save_llm_factors(today, top_items)
        log.info("  LLM因子 -> %s", LLM_FACTORS_DIR / f"{today}.json")

    # 打印摘要
    log.info("\n  [OK] %d 条, LLM分析 %d 条 -> %s", len(all_items), llm_count, out_path)
    log.info("  情绪总分: %d (多%d 空%d)", agg["total_sentiment"], agg["bullish_total"], agg["bearish_total"])

    # LLM分析汇总
    sentiments: dict[str, int] = {"看多": 0, "看空": 0, "中性": 0}
    risks: list[str] = []
    for it in top_items:
        a = it.get("llm_analysis", {})
        s = str(a.get("sentiment", "中性"))
        sentiments[s] = sentiments.get(s, 0) + 1
        risks.extend(a.get("risk_flags", []))
    log.info("  LLM判断: %s", sentiments)
    if risks:
        log.info("  风险信号: %s", ", ".join(sorted(set(risks[:5]))))


# ── 周汇总 ────────────────────────────────────────────────────────────────────


def _load_week_data(week_date: date | None = None) -> list[dict[str, object]]:
    """加载指定周的7天数据。"""
    if week_date is None:
        week_date = date.today()
    # 找到本周一
    monday = week_date - timedelta(days=week_date.weekday())
    days = [monday + timedelta(days=i) for i in range(7)]
    results = []
    for d in days:
        path = DAILY_DIR / f"{d.isoformat()}.json"
        if path.exists():
            results.append(json.loads(path.read_text(encoding="utf-8")))
    return results


def _parse_daily_dict_field(val: object) -> dict[str, int]:
    """解析日度JSON中的字典字段，兼容dict和pipe-separated str两种格式。"""
    if isinstance(val, dict):
        return val
    if isinstance(val, str) and val:
        # pipe-separated: "通信|电子|计算机" → 无分数，返回计数
        return {s: 1 for s in val.split("|") if s}
    return {}


def _compress_week(days_data: list[dict[str, object]]) -> str:
    """将7天数据压缩成500字以内的文本摘要。"""
    if not days_data:
        return "本周无数据"

    total_items = sum(d.get("item_count", 0) for d in days_data)
    total_sentiment = sum(d.get("total_sentiment", 0) for d in days_data)

    # 汇总板块
    sector_totals: dict[str, int] = {}
    for d in days_data:
        for s, v in _parse_daily_dict_field(d.get("top_sectors")).items():
            sector_totals[s] = sector_totals.get(s, 0) + v
    top_sectors = sorted(sector_totals.items(), key=lambda x: -x[1])[:3]

    # 汇总热股
    stock_totals: dict[str, int] = {}
    for d in days_data:
        for s, v in _parse_daily_dict_field(d.get("top_stocks")).items():
            stock_totals[s] = stock_totals.get(s, 0) + v
    top_stocks = sorted(stock_totals.items(), key=lambda x: -x[1])[:5]

    # 研报评级
    rating_totals: dict[str, int] = {}
    for d in days_data:
        for r, v in _parse_daily_dict_field(d.get("report_ratings")).items():
            if r:
                rating_totals[r] = rating_totals.get(r, 0) + v

    bull = sum(d.get("bullish_total", 0) for d in days_data)
    bear = sum(d.get("bearish_total", 0) for d in days_data)

    lines = [
        f"本周新闻/研报 {total_items} 条，情绪分 {total_sentiment}（多{bull}空{bear}）",
        f"看多板块: {', '.join(f'{k}({v:+d})' for k, v in top_sectors)}" if top_sectors else "无明确板块信号",
        f"热股: {', '.join(f'{k}({v})' for k, v in top_stocks)}" if top_stocks else "",
        f"研报评级: {rating_totals}" if rating_totals else "",
    ]
    return "\n".join(l for l in lines if l)


def run_weekly(week_date: date | None = None) -> None:
    """周汇总：读7天 → 压缩 → 存JSON。不调LLM。"""
    WEEKLY_DIR.mkdir(parents=True, exist_ok=True)
    if week_date is None:
        week_date = date.today()

    monday = week_date - timedelta(days=week_date.weekday())
    week_id = f"{monday.isocalendar().year}-W{monday.isocalendar().week:02d}"
    out_path = WEEKLY_DIR / f"{week_id}.json"

    log.info(f"[weekly] 汇总 {week_id}...")

    days_data = _load_week_data(week_date)
    if not days_data:
        log.warning("本周无日数据")
        return

    summary = _compress_week(days_data)

    result = {
        "week_id": week_id,
        "date_range": f"{monday.isoformat()} ~ {(monday + timedelta(days=6)).isoformat()}",
        "days_with_data": len(days_data),
        "summary": summary,
        "day_count": len(days_data),
    }

    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info(f"  [OK] {len(days_data)} 天数据 -> {out_path}")
    log.info(f"  {summary}")


# ── LLM 周报 ─────────────────────────────────────────────────────────────────


def _compress_llm_analysis(days_data: list[dict[str, object]]) -> str:
    """将7天的LLM分析压缩为周报prompt用的文本。"""
    lines: list[str] = []
    sector_sentiments: dict[str, list[str]] = {}
    all_risks: list[str] = []
    item_count = 0

    for day in days_data:
        day_date = day.get("date", "")
        for it in day.get("items", []):
            a = it.get("llm_analysis")
            if not a:
                continue
            item_count += 1
            src = it.get("source", "")
            name = it.get("stock_name", "") or it.get("title", "")[:30]
            s = a.get("sentiment", "中性")
            conf = a.get("confidence", 0)
            kp = a.get("key_points", "")
            lines.append(f"  {day_date} [{src}] {name}: {s}(conf={conf:.1f}) {kp}")

            for sector, impact in a.get("sector_impact", {}).items():
                sector_sentiments.setdefault(sector, []).append(f"{impact}")
            all_risks.extend(a.get("risk_flags", []))

    # 板块汇总
    sector_summary: list[str] = []
    for sector, impacts in sector_sentiments.items():
        bull = sum(1 for i in impacts if "利好" in i)
        bear = sum(1 for i in impacts if "利空" in i)
        label = "看多" if bull > bear else ("看空" if bear > bull else "中性")
        sector_summary.append(f"{sector}:{label}(利好{bull}/利空{bear})")

    result_parts = [f"本周LLM分析 {item_count} 条:"]
    if sector_summary:
        result_parts.append(f"板块: {', '.join(sector_summary)}")
    if all_risks:
        unique_risks = list(dict.fromkeys(all_risks))[:10]
        result_parts.append(f"风险: {', '.join(unique_risks)}")
    result_parts.append("--- 逐条 ---")
    result_parts.extend(lines[:80])  # 最多80条

    return "\n".join(result_parts)


def _extract_weekly_factors(days_data: list[dict[str, object]]) -> dict[str, object]:
    """从7天日度数据中提取周度因子，用于因子挖掘。"""
    # 板块情绪因子
    sector_sentiment: dict[str, int] = {}
    sector_count: dict[str, int] = {}
    for d in days_data:
        for sector, score in _parse_daily_dict_field(d.get("top_sectors")).items():
            sector_sentiment[sector] = sector_sentiment.get(sector, 0) + score
            sector_count[sector] = sector_count.get(sector, 0) + 1

    # LLM因子（从llm_factors/文件加载）
    llm_sector_score: dict[str, list[float]] = {}
    llm_risk_flags: list[str] = []
    llm_sentiments: dict[str, int] = {"看多": 0, "看空": 0, "中性": 0}
    llm_item_count = 0
    for d in days_data:
        dt = d.get("date", "")
        if not dt:
            continue
        lf = _load_daily_llm_factors(dt)
        if not lf:
            continue
        llm_item_count += lf.get("item_count", 0)
        for sector, score in lf.get("sector_score", {}).items():
            llm_sector_score.setdefault(sector, []).append(score)
        llm_risk_flags.extend(lf.get("risk_flags", []))
        for label, cnt in lf.get("sentiment_distribution", {}).items():
            llm_sentiments[label] = llm_sentiments.get(label, 0) + cnt

    sector_llm_score: dict[str, float] = {}
    for sector, scores in llm_sector_score.items():
        sector_llm_score[sector] = round(sum(scores) / len(scores), 3)

    # 整体情绪因子
    total_bullish = sum(d.get("bullish_total", 0) for d in days_data)
    total_bearish = sum(d.get("bearish_total", 0) for d in days_data)
    total_sentiment = sum(d.get("total_sentiment", 0) for d in days_data)
    item_count = sum(d.get("item_count", 0) for d in days_data)

    # 研报评级分布（daily JSON存为 rating_买入, rating_增持 等独立key）
    rating_totals: dict[str, int] = {}
    for d in days_data:
        for k, v in d.items():
            if k.startswith("rating_") and isinstance(v, (int, float)):
                label = k.removeprefix("rating_")
                if label:
                    rating_totals[label] = rating_totals.get(label, 0) + int(v)

    # 信号类型分布
    signal_dist: dict[str, int] = {}
    for d in days_data:
        for k, v in d.items():
            if k.startswith("signal_") and isinstance(v, (int, float)):
                signal_dist[k] = signal_dist.get(k, 0) + int(v)

    return {
        "sector_sentiment": dict(sorted(sector_sentiment.items(), key=lambda x: -x[1])),
        "sector_count": sector_count,
        "sector_llm_score": dict(sorted(sector_llm_score.items(), key=lambda x: -x[1])),
        "llm_sentiment_distribution": llm_sentiments,
        "llm_item_count": llm_item_count,
        "llm_risk_flags": list(dict.fromkeys(llm_risk_flags)),
        "total_sentiment": total_sentiment,
        "total_bullish": total_bullish,
        "total_bearish": total_bearish,
        "bull_bear_ratio": round(total_bullish / max(total_bearish, 1), 2),
        "item_count": item_count,
        "rating_distribution": rating_totals,
        "signal_distribution": signal_dist,
    }


def generate_weekly_report(
    week_date: date | None = None,
    provider_name: str | None = None,
) -> None:
    """周报：读7天daily → 提取因子 + deepseek生成周报。"""
    WEEKLY_DIR.mkdir(parents=True, exist_ok=True)
    if week_date is None:
        week_date = date.today()
    provider_name = _resolve_report_provider(provider_name)

    monday = week_date - timedelta(days=week_date.weekday())
    week_id = f"{monday.isocalendar().year}-W{monday.isocalendar().week:02d}"
    out_path = WEEKLY_DIR / f"{week_id}_report.json"

    log.info(f"[weekly-report] 生成 {week_id} 周报...")

    days_data = _load_week_data(week_date)
    if not days_data:
        log.warning("本周无日数据")
        return

    # 提取周度因子
    factors = _extract_weekly_factors(days_data)
    log.info(f"  因子: {factors['item_count']}条, 情绪{factors['total_sentiment']:+d}, 多空比{factors['bull_bear_ratio']}")

    # 压缩LLM分析（如有）
    has_llm = any(
        it.get("llm_analysis")
        for d in days_data
        for it in d.get("items", [])
    )
    analysis_text = _compress_llm_analysis(days_data) if has_llm else "本周无LLM分析数据"

    # 规则汇总
    rule_summary = _compress_week(days_data)

    # 调大模型生成周报
    from core.llm_provider import get_provider

    system = "你是A股基金投资周报撰写者。根据本周数据，撰写简洁专业的周报。输出格式：1.总览 2.板块分析 3.风险提示 4.下周关注。"
    user = f"""本周规则汇总:
{rule_summary}

本周LLM分析详情:
{analysis_text}

请撰写本周投资周报，500字以内。重点突出：板块强弱、风险信号、值得关注的标的。"""

    log.info(f"  调用 {provider_name} 生成周报...")
    try:
        from core.llm_provider import get_model
        provider = get_provider(provider_name)
        report = provider.chat(system=system, user=user, model=get_model(provider_name), temperature=0.3, top_p=0.9)
    except Exception as e:
        log.error("周报生成失败: %s", e)
        report = "周报生成失败"

    result = {
        "week_id": week_id,
        "date_range": f"{monday.isoformat()} ~ {(monday + timedelta(days=6)).isoformat()}",
        "days_with_data": len(days_data),
        "report": report,
        **factors,
        "generated_at": datetime.now().isoformat(),
        "model": provider_name,
    }
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    log.info(f"\n  [OK] 周报 -> {out_path}")
    log.info(f"  板块情绪: {list(factors['sector_sentiment'].items())[:5]}")
    log.info(f"  LLM板块: {list(factors['sector_llm_score'].items())[:5]}")
    log.info(f"\n{'='*60}")
    log.info(report)
    log.info(f"{'='*60}")


# ── 月汇总 ────────────────────────────────────────────────────────────────────


def _load_month_data(year: int, month: int) -> list[dict[str, object]]:
    """加载指定月的所有周数据。"""
    results = []
    for path in sorted(WEEKLY_DIR.glob(f"{year}-W*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        # 检查是否属于该月
        date_range = data.get("date_range", "")
        if date_range:
            start_str = date_range.split("~")[0].strip()
            try:
                start_date = date.fromisoformat(start_str)
                if start_date.year == year and start_date.month == month:
                    results.append(data)
            except ValueError:
                pass
    return results


def run_monthly(year: int | None = None, month: int | None = None) -> None:
    """月汇总：读4周 → 提取因子 → 存JSON。不调LLM。"""
    MONTHLY_DIR.mkdir(parents=True, exist_ok=True)
    today = date.today()
    if year is None:
        year = today.year
    if month is None:
        month = today.month

    month_id = f"{year}-{month:02d}"
    out_path = MONTHLY_DIR / f"{month_id}.json"

    log.info(f"[monthly] 汇总 {month_id}...")

    weeks = _load_month_data(year, month)
    if not weeks:
        log.warning("本月无周数据")
        return

    # 提取月度因子
    factors = _extract_monthly_factors(weeks)

    # 合并所有周的摘要
    all_summaries = [w.get("summary", "") for w in weeks if w.get("summary")]
    combined = "\n---\n".join(all_summaries)

    result = {
        "month_id": month_id,
        **factors,
        "combined_summary": combined,
    }

    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info(f"  [OK] {len(weeks)} 周数据 -> {out_path}")
    log.info(f"  情绪{factors['total_sentiment']:+d}, 板块{list(factors['sector_sentiment'].items())[:3]}")


def _extract_monthly_factors(weeks: list[dict[str, object]]) -> dict[str, object]:
    """从4周周报数据中提取月度因子。"""
    # 板块情绪：跨周聚合
    sector_sentiment: dict[str, int] = {}
    sector_llm: dict[str, list[float]] = {}
    for w in weeks:
        for sector, score in w.get("sector_sentiment", {}).items():
            sector_sentiment[sector] = sector_sentiment.get(sector, 0) + score
        for sector, score in w.get("sector_llm_score", {}).items():
            sector_llm.setdefault(sector, []).append(score)

    # 月度LLM板块均值
    sector_llm_monthly: dict[str, float] = {}
    for sector, scores in sector_llm.items():
        sector_llm_monthly[sector] = round(sum(scores) / len(scores), 3)

    # 整体情绪
    total_sentiment = sum(w.get("total_sentiment", 0) for w in weeks)
    total_bullish = sum(w.get("total_bullish", 0) for w in weeks)
    total_bearish = sum(w.get("total_bearish", 0) for w in weeks)
    item_count = sum(w.get("item_count", 0) for w in weeks)

    # 风险汇总
    all_risks: list[str] = []
    for w in weeks:
        all_risks.extend(w.get("llm_risk_flags", []))

    # LLM情绪汇总
    llm_sentiments: dict[str, int] = {"看多": 0, "看空": 0, "中性": 0}
    for w in weeks:
        for label, cnt in w.get("llm_sentiment_distribution", {}).items():
            llm_sentiments[label] = llm_sentiments.get(label, 0) + cnt

    # 研报评级
    rating_totals: dict[str, int] = {}
    for w in weeks:
        for r, v in w.get("rating_distribution", {}).items():
            rating_totals[r] = rating_totals.get(r, 0) + v

    # 板块趋势：第4周 vs 第1周
    sector_trend: dict[str, str] = {}
    if len(weeks) >= 2:
        first_sectors = weeks[0].get("sector_sentiment", {})
        last_sectors = weeks[-1].get("sector_sentiment", {})
        all_sector_keys = set(first_sectors) | set(last_sectors)
        for s in all_sector_keys:
            v1 = first_sectors.get(s, 0)
            v4 = last_sectors.get(s, 0)
            if v4 > v1 * 1.2:
                sector_trend[s] = "升温"
            elif v4 < v1 * 0.8:
                sector_trend[s] = "降温"
            else:
                sector_trend[s] = "平稳"

    return {
        "sector_sentiment": dict(sorted(sector_sentiment.items(), key=lambda x: -x[1])),
        "sector_llm_score": dict(sorted(sector_llm_monthly.items(), key=lambda x: -x[1])),
        "sector_trend": sector_trend,
        "llm_sentiment_distribution": llm_sentiments,
        "total_sentiment": total_sentiment,
        "total_bullish": total_bullish,
        "total_bearish": total_bearish,
        "bull_bear_ratio": round(total_bullish / max(total_bearish, 1), 2),
        "item_count": item_count,
        "rating_distribution": rating_totals,
        "risk_flags": list(dict.fromkeys(all_risks))[:15],
        "weeks_count": len(weeks),
    }


def generate_monthly_report(
    year: int | None = None,
    month: int | None = None,
    provider_name: str | None = None,
) -> None:
    """月报：读4周 → 提取因子 + deepseek生成月度报告。"""
    MONTHLY_DIR.mkdir(parents=True, exist_ok=True)
    today = date.today()
    if year is None:
        year = today.year
    if month is None:
        month = today.month
    provider_name = _resolve_report_provider(provider_name)

    month_id = f"{year}-{month:02d}"
    out_path = MONTHLY_DIR / f"{month_id}_report.json"

    log.info(f"[monthly-report] 生成 {month_id} 月报...")

    weeks = _load_month_data(year, month)
    if not weeks:
        log.warning("本月无周数据")
        return

    # 提取月度因子
    factors = _extract_monthly_factors(weeks)
    log.info(f"  因子: {factors['item_count']}条, 情绪{factors['total_sentiment']:+d}, 多空比{factors['bull_bear_ratio']}")

    # 合并所有周的摘要
    all_summaries = [w.get("summary", "") for w in weeks if w.get("summary")]
    combined = "\n---\n".join(all_summaries)

    # 检查是否有周报LLM分析
    weekly_reports: list[str] = []
    for path in sorted(WEEKLY_DIR.glob(f"{year}-W*_report.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("report"):
                weekly_reports.append(data["report"])
        except Exception as e:
            log.debug("读取周报%s失败: %s", path.name, e)

    # 构建prompt
    from core.llm_provider import get_provider

    system = "你是A股基金投资月报撰写者。根据本月数据，撰写专业的月度投资报告。输出格式：1.月度总览 2.板块轮动分析 3.政策环境评估 4.风险与机遇 5.下月展望。"
    user = f"""本月规则汇总（{len(weeks)}周）:
{combined}

本月周报详情:
{chr(10).join(weekly_reports[:4]) if weekly_reports else "无周报数据"}

请撰写本月投资月报，800字以内。重点突出：月度板块强弱变化、政策信号汇总、中长期趋势判断。"""

    log.info(f"  调用 {provider_name} 生成月报...")
    try:
        from core.llm_provider import get_model
        provider = get_provider(provider_name)
        report = provider.chat(system=system, user=user, model=get_model(provider_name), temperature=0.3, top_p=0.9)
    except Exception as e:
        log.error("月报生成失败: %s", e)
        report = "月报生成失败"

    result = {
        "month_id": month_id,
        "weeks_count": len(weeks),
        "report": report,
        **factors,
        "generated_at": datetime.now().isoformat(),
        "model": provider_name,
    }
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    log.info(f"\n  [OK] 月报 -> {out_path}")
    log.info(f"  板块情绪: {list(factors['sector_sentiment'].items())[:5]}")
    log.info(f"  板块趋势: {list(factors.get('sector_trend', {}).items())[:5]}")
    log.info(f"\n{'='*60}")
    log.info(report)
    log.info(f"{'='*60}")


# ── 入口 ──────────────────────────────────────────────────────────────────────


def main() -> None:
    if len(sys.argv) < 2:
        log.info("用法: python tools/news_fetch.py daily|daily-llm|weekly|weekly-report|monthly|monthly-report")
        sys.exit(1)

    mode = sys.argv[1].lower()

    if mode == "daily":
        codes = sys.argv[2:] if len(sys.argv) > 2 else None
        run_daily(codes)
    elif mode == "daily-llm":
        codes = sys.argv[2:] if len(sys.argv) > 2 else None
        run_daily_with_llm(codes)
    elif mode == "weekly":
        run_weekly()
    elif mode == "weekly-report":
        generate_weekly_report()
    elif mode == "monthly":
        run_monthly()
    elif mode == "monthly-report":
        generate_monthly_report()
    else:
        log.info(f"未知模式: {mode}")
        sys.exit(1)


if __name__ == "__main__":
    main()
