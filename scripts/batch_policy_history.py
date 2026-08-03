"""批量拉取历史CCTV新闻 → 关键词政策评分 → 输出CSV。

用法:
    python scripts/batch_policy_history.py                # 默认180天
    python scripts/batch_policy_history.py --days 30      # 30天
    python scripts/batch_policy_history.py --start 2025-01-01 --end 2026-06-29
"""

from __future__ import annotations

import argparse
import json
import logging
import sys

log = logging.getLogger(__name__)
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR

RAW_NEWS_DIR = DATA_DIR / "news" / "raw"
DAILY_FACTOR_DIR = DATA_DIR / "factor" / "daily"
OUTPUT_CSV = DATA_DIR / "historical" / "cctv_policy_daily.csv"

# Legacy aliases
POLICY_DIR = DAILY_FACTOR_DIR
SIGNAL_POLICY_DIR = RAW_NEWS_DIR


# ── 关键词评分规则（本地，不用LLM）────────────────────────────────────────────

# 高分关键词（真金白银/正式操作）
HIGH_KEYWORDS = {
    # 直接资金
    "拨款": 9, "专项资金": 9, "超长期特别国债": 10, "降准": 10, "降息": 10,
    "转移支付": 9, "财政补贴": 8, "减税": 8, "免税": 8, "退税": 8,
    "留抵退税": 8, "增值税减免": 8,
    # 政府融资
    "专项债": 7, "国债发行": 7, "地方债": 7, "主权债券": 6,
    # 国资操作
    "汇金增持": 8, "社保基金": 7, "央企重组": 7, "国资入场": 7,
    # 正式文件
    "国务院": 7, "审议通过": 7, "印发": 6, "部署": 5, "通知": 5,
    # 央行操作
    "MLF": 8, "逆回购": 6, "结构性货币政策": 7,
}

# 中分关键词（政策效果/地方政策）
MID_KEYWORDS = {
    "公积金": 5, "贷款额度": 5, "消费补贴": 5, "消费券": 5,
    "优化": 4, "实施方案": 5, "扶持": 4, "优惠": 4, "减免": 5,
    "多地": 4, "效果显现": 4,
}

# 低分关键词（方向性表态）
LOW_KEYWORDS = {
    "鼓励": 2, "引导": 2, "支持": 2, "重点培育": 3, "大力发展": 2,
    "战略性新兴产业": 3, "扩大内需": 2, "促进消费": 2,
}

# 负分关键词（利空/规范）
NEG_KEYWORDS = {
    "规范": -3, "整治": -4, "清理": -3, "淘汰落后产能": -4,
    "专项整治": -5, "提质升级": -2, "有序清理": -3,
}

# 排除词（外国/无关）
EXCLUDE_KEYWORDS = {
    "美联储", "日本央行", "欧洲央行", "韩国央行", "英国央行",
    "党建", "人事选举", "文化活动",
}


def score_policy_item(title: str) -> tuple[int, str]:
    """对单条新闻做关键词政策评分。返回 (score, reason)。"""
    # 排除外国/无关
    for kw in EXCLUDE_KEYWORDS:
        if kw in title:
            return 0, f"排除: {kw}"

    best_score = 0
    best_reason = ""

    # 负分优先
    for kw, s in NEG_KEYWORDS.items():
        if kw in title and s < best_score:
            best_score = s
            best_reason = f"利空: {kw}"

    # 高分
    for kw, s in HIGH_KEYWORDS.items():
        if kw in title and s > best_score:
            best_score = s
            best_reason = f"高分: {kw}"

    # 中分
    if best_score < 5:
        for kw, s in MID_KEYWORDS.items():
            if kw in title and s > best_score:
                best_score = s
                best_reason = f"中分: {kw}"

    # 低分
    if best_score < 3:
        for kw, s in LOW_KEYWORDS.items():
            if kw in title and s > best_score:
                best_score = s
                best_reason = f"低分: {kw}"

    return best_score, best_reason


# ── 主流程 ────────────────────────────────────────────────────────────────────

def fetch_cctv_day(target: date) -> list[dict]:
    """拉取单天CCTV新闻。"""
    import akshare as ak
    try:
        df = ak.news_cctv(date=target.strftime("%Y%m%d"))
        if df is None or df.empty:
            return []
        items = []
        for _, row in df.iterrows():
            title = str(row.get("title", ""))
            content = str(row.get("content", ""))
            items.append({
                "source": "央视新闻",
                "date": target.isoformat(),
                "title": title[:100],
                "content": content,
            })
        return items
    except Exception:
        return []


def run(start: date, end: date) -> None:
    POLICY_DIR.mkdir(parents=True, exist_ok=True)
    SIGNAL_POLICY_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_CSV.parent.mkdir(parents=True, exist_ok=True)

    rows = []
    current = start
    total_days = (end - start).days + 1
    fetched = 0

    while current <= end:
        # 跳过已有policy JSON的日期
        policy_file = POLICY_DIR / f"{current.isoformat()}.json"
        signal_file = SIGNAL_POLICY_DIR / f"{current.isoformat()}.json"

        if policy_file.exists():
            # 已有LLM分析结果，直接读取（平铺格式）
            try:
                data = json.loads(policy_file.read_text("utf-8"))
                rows.append({
                    "date": current.isoformat(),
                    "source": "llm",
                    "total_score": data.get("policy_total_score", 0),
                    "composite_score": data.get("policy_composite_score", 0),
                    "real_count": data.get("policy_real_count", 0),
                    "fake_count": data.get("policy_fake_count", 0),
                    "active_sectors": data.get("active_sectors", ""),
                })
            except Exception as e:
                log.debug("已有政策数据读取失败 %s: %s", target, e)
            current += timedelta(days=1)
            continue

        # 拉取CCTV
        items = fetch_cctv_day(current)
        fetched += 1

        if items:
            # 关键词评分
            scored = []
            for it in items:
                score, reason = score_policy_item(it["title"])
                if score > 0:
                    scored.append({**it, "score": score, "reason": reason})

            # 保存到news/raw
            signal_file.write_text(json.dumps({
                "date": current.isoformat(),
                "fetched_at": pd.Timestamp.now().isoformat(),
                "category": "政策信号",
                "item_count": len(scored),
                "items": scored,
            }, ensure_ascii=False, indent=2), encoding="utf-8")

            # 聚合
            total_score = sum(s["score"] for s in scored)
            real_count = len([s for s in scored if s["score"] >= 5])
            rows.append({
                "date": current.isoformat(),
                "source": "keyword",
                "total_score": total_score,
                "composite_score": total_score,  # 关键词模式无duration/speed
                "real_count": real_count,
                "fake_count": len(items) - len(scored),
                "active_sectors": "",
            })

        # 限速：每5天暂停1秒
        if fetched % 5 == 0:
            time.sleep(1)

        # 进度
        days_done = (current - start).days + 1
        if days_done % 20 == 0:
            print(f"  [{days_done}/{total_days}] {current.isoformat()} ...")

        current += timedelta(days=1)

    # 输出CSV
    if rows:
        df = pd.DataFrame(rows)
        df = df.sort_values("date")
        df.to_csv(OUTPUT_CSV, index=False, encoding="utf-8-sig")
        print(f"\n[OK] {len(df)}天 -> {OUTPUT_CSV}")

        # 统计
        keyword_days = df[df["source"] == "keyword"]
        llm_days = df[df["source"] == "llm"]
        print(f"  关键词模式: {len(keyword_days)}天")
        print(f"  LLM模式: {len(llm_days)}天")
        print(f"  有政策信号的天数: {len(df[df['real_count'] > 0])}")
        print(f"  平均每日政策分: {df['total_score'].mean():.1f}")
        print(f"  最高政策分: {df['total_score'].max():.1f} ({df.loc[df['total_score'].idxmax(), 'date']})")
    else:
        print("  无数据")


def main() -> None:
    parser = argparse.ArgumentParser(description="批量拉取历史CCTV政策信号")
    parser.add_argument("--days", type=int, default=180, help="回看天数")
    parser.add_argument("--start", type=str, help="起始日期 (YYYY-MM-DD)")
    parser.add_argument("--end", type=str, help="结束日期 (YYYY-MM-DD)")
    args = parser.parse_args()

    if args.start and args.end:
        start = date.fromisoformat(args.start)
        end = date.fromisoformat(args.end)
    else:
        end = date.today()
        start = end - timedelta(days=args.days)

    print(f"批量拉取CCTV政策信号: {start} ~ {end} ({(end-start).days+1}天)")
    run(start, end)


if __name__ == "__main__":
    main()
