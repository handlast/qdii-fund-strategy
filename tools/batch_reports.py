"""批量研报量化管道：拉取股票池研报 → 规则量化 → 输出信号表。

用法:
    python tools/batch_reports.py hs300          # 沪深300
    python tools/batch_reports.py zz500          # 中证500
    python tools/batch_reports.py custom 600519 000858 300750
    python tools/batch_reports.py holdings       # 当前持仓重仓股
"""

from __future__ import annotations

import json
import logging
import sys

log = logging.getLogger(__name__)
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR

REPORT_DIR = DATA_DIR / "reports"
BATCH_DIR = REPORT_DIR / "batch"

# ── 券商权威度 ───────────────────────────────────────────────────────────────

TOP_BROKERS = {
    "中信证券", "中金公司", "国泰君安", "华泰证券", "招商证券",
    "海通证券", "中信建投", "广发证券", "申万宏源", "兴业证券",
    "东方证券", "国信证券", "长江证券", "平安证券", "光大证券",
}

RATING_SCORE = {
    "买入": 2, "强烈推荐": 2, "推荐": 2,
    "增持": 1, "优于大市": 1,
    "中性": 0, "持有": 0, "同步大市": 0, "谨慎增持": 1,
    "减持": -1, "回避": -1, "弱于大市": -1,
    "卖出": -2,
}


def _get_stock_pool(name: str) -> list[str]:
    """获取股票池代码列表。"""
    import akshare as ak
    if name == "hs300":
        df = ak.index_stock_cons(symbol="000300")
        return df.iloc[:, 0].astype(str).tolist()
    elif name == "zz500":
        df = ak.index_stock_cons(symbol="000905")
        return df.iloc[:, 0].astype(str).tolist()
    elif name == "holdings":
        from tools.news_fetch import _get_fund_holdings_codes
        return _get_fund_holdings_codes()
    elif name == "custom":
        return []
    else:
        print(f"未知股票池: {name}")
        sys.exit(1)


def _fetch_reports_first_page(code: str) -> list[dict] | None:
    """只取第1页（最新~100条）研报，返回原始dict列表。"""
    import requests
    url = "https://reportapi.eastmoney.com/report/list"
    params = {
        "industryCode": "*",
        "pageSize": "5000",
        "industry": "*",
        "rating": "*",
        "ratingChange": "*",
        "beginTime": "2000-01-01",
        "endTime": f"{datetime.now().year + 1}-01-01",
        "pageNo": "1",
        "fields": "",
        "qType": "0",
        "orgCode": "",
        "code": code,
        "rcode": "",
        "p": "1",
        "pageNum": "1",
        "pageNumber": "1",
    }
    try:
        r = requests.get(url, params=params, timeout=15)
        data = r.json()
        items = data.get("data")
        if not items:
            return None
        return items
    except Exception as e:
        log.debug("研报数据获取失败: %s", e)
        return None


def quantify_report(item: dict) -> dict:
    """单条研报规则量化。返回信号字典。"""
    title = str(item.get("title", ""))
    rating = str(item.get("emRatingName", ""))
    broker = str(item.get("orgSName", ""))
    pub_date = str(item.get("publishDate", ""))[:10]

    # 评级分
    rating_score = RATING_SCORE.get(rating, 0)

    # 券商权威度
    broker_weight = 1.2 if broker in TOP_BROKERS else 1.0

    # 标题关键词
    bullish = sum(1 for k in ("利好", "超预期", "上调", "增持", "买入", "推荐",
                              "增长", "盈利改善", "业绩翻倍", "景气", "复苏",
                              "放量", "突破", "创新高") if k in title)
    bearish = sum(1 for k in ("利空", "低于预期", "下调", "减持", "卖出", "回避",
                              "暴雷", "亏损", "违约", "债务", "处罚",
                              "退市", "跌停") if k in title)
    keyword_score = bullish - bearish

    # 时效衰减
    try:
        days_old = (date.today() - date.fromisoformat(pub_date)).days
    except (ValueError, TypeError):
        days_old = 999
    if days_old <= 30:
        recency = 1.0
    elif days_old <= 90:
        recency = 0.7
    elif days_old <= 180:
        recency = 0.4
    else:
        recency = 0.2

    # 综合分 = (评级分 + 关键词分) × 权威度 × 时效
    signal_score = (rating_score + keyword_score * 0.5) * broker_weight * recency

    # EPS/PE 直接取 API 字段
    eps = 0.0
    pe = 0.0
    for key in ("predictThisYearEps", "predictNextYearEps"):
        val = item.get(key)
        if val and str(val).strip():
            eps = float(val)
            break
    for key in ("predictThisYearPe", "predictNextYearPe"):
        val = item.get(key)
        if val and str(val).strip():
            pe = float(val)
            break

    return {
        "title": title[:100],
        "rating": rating,
        "rating_score": rating_score,
        "broker": broker,
        "broker_weight": broker_weight,
        "pub_date": pub_date,
        "days_old": days_old,
        "recency": recency,
        "keyword_score": keyword_score,
        "signal_score": round(signal_score, 3),
        "eps": eps,
        "pe": pe,
    }


def quantify_stock(code: str, items: list[dict] | None) -> dict:
    """单只股票的研报聚合量化。"""
    if not items:
        return {"code": code, "report_count": 0}

    reports = [quantify_report(it) for it in items]

    if not reports:
        return {"code": code, "report_count": 0}

    # 聚合
    scores = [r["signal_score"] for r in reports]
    ratings = [r["rating_score"] for r in reports]
    eps_vals = [r["eps"] for r in reports if r["eps"] > 0]

    # EPS修订趋势：最近报告 vs 前一份
    recent_eps = [r["eps"] for r in reports[:10] if r["eps"] > 0]
    eps_revision = 0
    if len(recent_eps) >= 2:
        eps_revision = (recent_eps[0] - recent_eps[1]) / recent_eps[1] * 100

    # 评级共识
    avg_rating = sum(ratings) / len(ratings) if ratings else 0
    cover_count = len(set(r["broker"] for r in reports))
    consensus = avg_rating * (1 + 0.1 * min(cover_count, 10))  # 覆盖越多越可信

    # 最近30天研报数
    recent_30d = sum(1 for r in reports if r["days_old"] <= 30)

    return {
        "code": code,
        "report_count": len(reports),
        "cover_brokers": cover_count,
        "recent_30d": recent_30d,
        "avg_signal": round(sum(scores) / len(scores), 3),
        "avg_rating": round(avg_rating, 3),
        "consensus": round(consensus, 3),
        "eps_latest": round(recent_eps[0], 2) if recent_eps else 0,
        "eps_revision_pct": round(eps_revision, 2),
        "pe_latest": round(reports[0]["pe"], 2) if reports[0]["pe"] else 0,
        "top_rating": max(set(r["rating"] for r in reports),
                         key=lambda x: sum(1 for r in reports if r["rating"] == x)),
        "top_broker": reports[0]["broker"],
        "reports": reports[:5],  # 保留最近5条明细
    }


def run_batch(stock_pool: str, codes: list[str] | None = None, pages: int = 1) -> None:
    """批量研报量化。"""
    BATCH_DIR.mkdir(parents=True, exist_ok=True)
    today = date.today().isoformat()

    if codes:
        pool_name = "custom"
        stock_codes = codes
    else:
        pool_name = stock_pool
        print(f"[batch] 获取 {pool_name} 成分股...")
        stock_codes = _get_stock_pool(stock_pool)

    print(f"[batch] {pool_name}: {len(stock_codes)} 只股票")
    print(f"[batch] 每只取第{pages}页研报，预估 {len(stock_codes) * 3 * pages / 60:.0f} 分钟")

    results = []
    failed = []
    t0 = time.time()

    for i, code in enumerate(stock_codes):
        try:
            if pages == 1:
                items = _fetch_reports_first_page(code)
            else:
                import akshare as ak
                df = ak.stock_research_report_em(symbol=code)
                if df is not None and not df.empty:
                    df = df.head(pages * 100)
                    # 转成 dict 列表
                    items = []
                    for _, row in df.iterrows():
                        items.append({
                            "title": str(row.iloc[3]),
                            "emRatingName": str(row.iloc[4]),
                            "orgSName": str(row.iloc[5]),
                            "publishDate": str(row.iloc[14]),
                            "predictThisYearEps": row.iloc[7] if pd.notna(row.iloc[7]) else "",
                            "predictThisYearPe": row.iloc[8] if pd.notna(row.iloc[8]) else "",
                        })
                else:
                    items = None

            q = quantify_stock(code, items)
            results.append(q)

            if (i + 1) % 10 == 0 or (i + 1) == len(stock_codes):
                elapsed = time.time() - t0
                eta = elapsed / (i + 1) * (len(stock_codes) - i - 1)
                print(f"  [{i+1}/{len(stock_codes)}] {code}: "
                      f"{q['report_count']}条, 信号={q.get('avg_signal', 0):.2f}, "
                      f"共识={q.get('consensus', 0):.2f} | "
                      f"ETA {eta/60:.0f}min")
        except Exception as e:
            failed.append(code)
            if (i + 1) % 50 == 0:
                print(f"  [{i+1}/{len(stock_codes)}] {code}: 失败 {e}")

        time.sleep(0.5)  # 限速

    elapsed = time.time() - t0

    # 排序：按综合信号分
    results.sort(key=lambda x: x.get("avg_signal", 0), reverse=True)

    # 输出
    out = {
        "date": today,
        "pool": pool_name,
        "stock_count": len(stock_codes),
        "success": len(results),
        "failed": len(failed),
        "elapsed_sec": round(elapsed, 1),
        "generated_at": datetime.now().isoformat(),
        "top_bullish": [r for r in results if r.get("avg_signal", 0) > 0][:20],
        "top_bearish": [r for r in results if r.get("avg_signal", 0) < 0][-10:],
        "top_consensus": sorted(results, key=lambda x: x.get("consensus", 0), reverse=True)[:20],
        "eps_up": sorted([r for r in results if r.get("eps_revision_pct", 0) > 0],
                         key=lambda x: x["eps_revision_pct"], reverse=True)[:20],
        "eps_down": sorted([r for r in results if r.get("eps_revision_pct", 0) < 0],
                           key=lambda x: x["eps_revision_pct"])[:10],
        "all": results,
    }

    out_path = BATCH_DIR / f"{pool_name}_{today}.json"
    out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    # 写入 DB
    from core.db import insert_report_signals_batch, load_signal_diff
    db_count = insert_report_signals_batch(results, today, pool_name)

    # 打印摘要
    print(f"\n{'='*60}")
    print(f"[batch] 完成: {len(results)}/{len(stock_codes)} 只, 失败{len(failed)}只, 耗时{elapsed/60:.1f}分钟")
    print(f"  保存: {out_path} (DB写入{db_count}条)")

    # 信号变化对比
    changes = load_signal_diff(pool_name, today)
    if changes:
        improved = [c for c in changes if c["signal_delta"] > 0]
        declined = [c for c in changes if c["signal_delta"] < 0]
        if improved:
            print(f"\n  信号提升(Top5 vs上次):")
            for c in improved[:5]:
                print(f"    {c['stock_code']}: {c['prev_signal']:.2f} -> {c['curr_signal']:.2f} "
                      f"(+{c['signal_delta']:.2f}) 共识{c['curr_consensus']:.2f}")
        if declined:
            print(f"\n  信号下降(Top5 vs上次):")
            for c in declined[-5:]:
                print(f"    {c['stock_code']}: {c['prev_signal']:.2f} -> {c['curr_signal']:.2f} "
                      f"({c['signal_delta']:.2f}) 共识{c['curr_consensus']:.2f}")

    if out["top_bullish"]:
        print(f"\n  信号最强(Top10):")
        for r in out["top_bullish"][:10]:
            print(f"    {r['code']}: 信号={r['avg_signal']:.2f} "
                  f"共识={r['consensus']:.2f} "
                  f"评级={r['top_rating']} "
                  f"券商={r['top_broker']} "
                  f"研报{r['report_count']}条")

    if out["top_consensus"]:
        print(f"\n  共识最强(Top10):")
        for r in out["top_consensus"][:10]:
            print(f"    {r['code']}: 共识={r['consensus']:.2f} "
                  f"覆盖{r['cover_brokers']}家 "
                  f"近30天{r['recent_30d']}条 "
                  f"评级={r['top_rating']}")

    if out["eps_up"]:
        print(f"\n  EPS上调(Top5):")
        for r in out["eps_up"][:5]:
            print(f"    {r['code']}: EPS修订={r['eps_revision_pct']:+.1f}% "
                  f"最新EPS={r['eps_latest']}")


def main() -> None:
    if len(sys.argv) < 2:
        print("用法: python tools/batch_reports.py hs300|zz500|holdings|custom [代码...]")
        sys.exit(1)

    pool = sys.argv[1].lower()
    codes = sys.argv[2:] if len(sys.argv) > 2 else None

    if pool == "custom" and not codes:
        print("custom 模式需要传入股票代码")
        sys.exit(1)

    run_batch(pool, codes)


if __name__ == "__main__":
    main()
