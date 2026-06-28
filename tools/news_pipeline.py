"""研报/新闻三层压缩管道：日提取 → 周汇总 → 月方向。

用法:
    python tools/news_pipeline.py daily     # 每日：拉新闻+研报，规则提取，存JSON（0 token）
    python tools/news_pipeline.py weekly    # 每周：7天信号压缩，1次LLM
    python tools/news_pipeline.py monthly   # 每月：4周方向合成，1次LLM
"""

from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

# ── 路径 ──────────────────────────────────────────────────────────────────────

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR

NEWS_DIR = DATA_DIR / "news"
DAILY_DIR = NEWS_DIR / "daily"
WEEKLY_DIR = NEWS_DIR / "weekly"
MONTHLY_DIR = NEWS_DIR / "monthly"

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
    "科技": ("科技", "半导体", "芯片", "AI", "人工智能", "云计算", "软件", "互联网", "算力", "英伟达", "苹果", "微软", "谷歌", "台积电"),
    "医药": ("医药", "生物", "医疗", "制药", "创新药", "疫苗", "器械", "CXO"),
    "消费": ("消费", "零售", "食品", "饮料", "白酒", "酒店", "餐饮", "家电", "汽车"),
    "新能源": ("新能源", "光伏", "锂", "电池", "风电", "储能", "电动车", "充电桩"),
    "金融": ("银行", "保险", "证券", "券商", "金融", "地产", "房地产"),
    "周期": ("有色", "钢铁", "煤炭", "化工", "石油", "原油", "铜", "黄金"),
    "军工": ("军工", "国防", "航天", "导弹", "航空"),
}

# ── 每日提取 ──────────────────────────────────────────────────────────────────


def _extract_signals(text: str) -> dict[str, object]:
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

    return {
        "sentiment": sentiment,
        "bullish_count": bullish,
        "bearish_count": bearish,
        "sectors": sectors,
        "stock_codes": codes,
    }


def fetch_daily_cx() -> list[dict]:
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
        print(f"  [WARN] 财联社拉取失败: {e}")
        return []


def fetch_daily_baidu() -> list[dict]:
    """拉取百度经济日历。"""
    import akshare as ak
    try:
        df = ak.news_economic_baidu()
        items = []
        for _, row in df.iterrows():
            event = str(row.iloc[3]) if len(row) > 3 else ""
            importance = int(row.iloc[7]) if len(row) > 7 and pd.notna(row.iloc[7]) else 0
            sig = _extract_signals(event)
            items.append({
                "source": "百度经济",
                "title": event[:100],
                "importance": importance,
                **sig,
            })
        return items
    except Exception as e:
        print(f"  [WARN] 百度经济拉取失败: {e}")
        return []


def fetch_daily_weibo() -> list[dict]:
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
        print(f"  [WARN] 微博舆情拉取失败: {e}")
        return []


def _get_fund_holdings_codes() -> list[str]:
    """自动获取持仓基金的重仓股代码列表（A股）。"""
    import akshare as ak
    codes: list[str] = []
    from core.config import FUNDS
    for fund in FUNDS:
        fund_code = str(fund["code"])
        try:
            df = ak.fund_portfolio_hold_em(symbol=fund_code, date=str(date.today().year))
            if df is None or df.empty:
                continue
            col = df.columns[1]  # 股票代码列
            for raw in df[col].dropna().tolist():
                c = str(raw).strip()
                # 只要A股代码：6位数字
                if len(c) == 6 and c[0] in "036" and c not in codes:
                    codes.append(c)
        except Exception:
            pass
    # 补充社保重仓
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
        except Exception:
            pass
    return codes[:30]


def fetch_daily_reports(stock_codes: list[str] | None = None, max_per_stock: int = 300) -> list[dict]:
    """拉取个股研报。优先取有盈利预测+最近发布的权威报告。"""
    if not stock_codes:
        stock_codes = _get_fund_holdings_codes()
    if not stock_codes:
        print("  [WARN] 无重仓股代码，跳过研报拉取")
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
            print(f"    {code}: 拉取{len(recent)}条(有预测{recent['_has_forecast'].sum()}条)")
        except Exception as e:
            print(f"    {code}: 失败 {e}")
    return items


def _aggregate_daily(items: list[dict]) -> dict:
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


def run_daily(stock_codes: list[str] | None = None) -> None:
    """每日提取：拉取 → 规则提取 → 存JSON。"""
    DAILY_DIR.mkdir(parents=True, exist_ok=True)
    today = date.today().isoformat()
    out_path = DAILY_DIR / f"{today}.json"

    print(f"[daily] 拉取 {today} 新闻/研报...")

    all_items: list[dict] = []

    print("  财联社快讯...")
    all_items.extend(fetch_daily_cx())

    print("  百度经济日历...")
    all_items.extend(fetch_daily_baidu())

    print("  微博舆情...")
    all_items.extend(fetch_daily_weibo())

    # 个股研报（自动获取持仓重仓股）
    effective_codes = stock_codes or _get_fund_holdings_codes()
    if effective_codes:
        print(f"  个股研报 ({len(effective_codes)} 只)...")
        all_items.extend(fetch_daily_reports(effective_codes))
    else:
        print("  个股研报: 无持仓数据，跳过")

    agg = _aggregate_daily(all_items)

    # 写 JSON
    result = {
        "date": today,
        "fetched_at": datetime.now().isoformat(),
        "item_count": len(all_items),
        "aggregate": agg,
        "items": all_items,
    }
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    # 写 SQLite
    for it in all_items:
        it["news_date"] = today
    from core.db import insert_news_batch
    db_count = insert_news_batch(all_items)

    # 打印摘要
    print(f"\n  [OK] 保存 {len(all_items)} 条 (DB新增{db_count}) -> {out_path}")
    print(f"  情绪总分: {agg['total_sentiment']} (多{agg['bullish_total']} 空{agg['bearish_total']})")
    if agg["top_sectors"]:
        print(f"  板块: {', '.join(f'{k}({v:+d})' for k, v in agg['top_sectors'].items())}")
    if agg["top_stocks"]:
        print(f"  热股: {', '.join(f'{k}({v})' for k, v in list(agg['top_stocks'].items())[:5])}")
    if agg["report_ratings"]:
        print(f"  研报评级: {agg['report_ratings']}")


# ── 周汇总 ────────────────────────────────────────────────────────────────────


def _load_week_data(week_date: date | None = None) -> list[dict]:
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


def _compress_week(days_data: list[dict]) -> str:
    """将7天数据压缩成500字以内的文本摘要。"""
    if not days_data:
        return "本周无数据"

    total_items = sum(d.get("item_count", 0) for d in days_data)
    total_sentiment = sum(d.get("aggregate", {}).get("total_sentiment", 0) for d in days_data)

    # 汇总板块
    sector_totals: dict[str, int] = {}
    for d in days_data:
        for s, v in d.get("aggregate", {}).get("top_sectors", {}).items():
            sector_totals[s] = sector_totals.get(s, 0) + v
    top_sectors = sorted(sector_totals.items(), key=lambda x: -x[1])[:3]

    # 汇总热股
    stock_totals: dict[str, int] = {}
    for d in days_data:
        for s, v in d.get("aggregate", {}).get("top_stocks", {}).items():
            stock_totals[s] = stock_totals.get(s, 0) + v
    top_stocks = sorted(stock_totals.items(), key=lambda x: -x[1])[:5]

    # 研报评级
    rating_totals: dict[str, int] = {}
    for d in days_data:
        for r, v in d.get("aggregate", {}).get("report_ratings", {}).items():
            rating_totals[r] = rating_totals.get(r, 0) + v

    bull = sum(d.get("aggregate", {}).get("bullish_total", 0) for d in days_data)
    bear = sum(d.get("aggregate", {}).get("bearish_total", 0) for d in days_data)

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

    print(f"[weekly] 汇总 {week_id}...")

    days_data = _load_week_data(week_date)
    if not days_data:
        print("  [WARN] 本周无日数据")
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
    print(f"  [OK] {len(days_data)} 天数据 -> {out_path}")
    print(f"  {summary}")


# ── 月汇总 ────────────────────────────────────────────────────────────────────


def _load_month_data(year: int, month: int) -> list[dict]:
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
    """月汇总：读4周 → 合成方向 → 存JSON。不调LLM。"""
    MONTHLY_DIR.mkdir(parents=True, exist_ok=True)
    today = date.today()
    if year is None:
        year = today.year
    if month is None:
        month = today.month

    month_id = f"{year}-{month:02d}"
    out_path = MONTHLY_DIR / f"{month_id}.json"

    print(f"[monthly] 汇总 {month_id}...")

    weeks = _load_month_data(year, month)
    if not weeks:
        print("  [WARN] 本月无周数据")
        return

    # 合并所有周的摘要
    all_summaries = [w.get("summary", "") for w in weeks if w.get("summary")]
    combined = "\n---\n".join(all_summaries)

    result = {
        "month_id": month_id,
        "weeks_count": len(weeks),
        "combined_summary": combined,
    }

    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  [OK] {len(weeks)} 周数据 -> {out_path}")
    print(f"  摘要长度: {len(combined)} 字")


# ── 入口 ──────────────────────────────────────────────────────────────────────


def main() -> None:
    if len(sys.argv) < 2:
        print("用法: python tools/news_pipeline.py daily|weekly|monthly")
        sys.exit(1)

    mode = sys.argv[1].lower()

    if mode == "daily":
        # 默认查持仓基金的重仓股（可从命令行传入）
        codes = sys.argv[2:] if len(sys.argv) > 2 else None
        run_daily(codes)
    elif mode == "weekly":
        run_weekly()
    elif mode == "monthly":
        run_monthly()
    else:
        print(f"未知模式: {mode}")
        sys.exit(1)


if __name__ == "__main__":
    main()
