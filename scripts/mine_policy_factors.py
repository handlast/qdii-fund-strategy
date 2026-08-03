"""从现有政策数据挖掘额外因子。

补三类因子：
1. 保存已提取但丢失的 sector_impacts / duration / speed 到 factor/daily
2. 从 content 提取关键词密度因子（无需LLM）
3. 计算跨日模式因子（加速度、集中度、持续性）

用法:
    python scripts/mine_policy_factors.py                    # 全量
    python scripts/mine_policy_factors.py --keywords-only    # 只补关键词因子
    python scripts/mine_policy_factors.py --start 2026-01-01 --end 2026-06-30
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR

SIGNAL_DIR = DATA_DIR / "raw" / "signal"
FACTOR_DIR = DATA_DIR / "factor" / "daily"
OUTPUT_DIR = DATA_DIR / "factor" / "mined"

# ══════════════════════════════════════════════════════════════════════════════
# 关键词定义
# ══════════════════════════════════════════════════════════════════════════════

# 政策类型关键词
POLICY_KEYWORDS = {
    "subsidy": ["补贴", "补助", "财政支持", "专项资金", "奖补", "以旧换新"],
    "tax": ["减税", "免税", "税收优惠", "退税", "税率", "增值税", "所得税"],
    "bond": ["专项债", "地方债", "国债", "特别国债", "政府债券"],
    "soe": ["国企", "央企", "国资", "国有", "混改"],
    "political": ["政治局", "国务院", "中央", "总书记", "总理", "常务会议"],
    "monetary": ["降准", "降息", "MLF", "LPR", "逆回购", "公开市场"],
    "regulation": ["监管", "规范", "整顿", "整治", "查处"],
    "reform": ["改革", "开放", "试点", "创新", "转型"],
    "infrastructure": ["基建", "新基建", "铁路", "公路", "机场", "港口"],
    "consumption": ["消费", "内需", "扩大内需", "促消费"],
    "technology": ["科技", "芯片", "半导体", "人工智能", "AI", "数字经济"],
    "energy": ["能源", "新能源", "光伏", "风电", "储能", "碳中和"],
    "healthcare": ["医疗", "医药", "医保", "集采", "药品"],
    "real_estate": ["房地产", "楼市", "住房", "限购", "限贷"],
    "agriculture": ["农业", "粮食", "种业", "乡村振兴"],
}

# 情绪关键词
BULLISH_KEYWORDS = [
    "利好", "支持", "鼓励", "促进", "推动", "加快", "扩大", "提升",
    "优化", "完善", "加强", "保障", "扶持", "激励", "引导",
]
BEARISH_KEYWORDS = [
    "利空", "限制", "收紧", "整顿", "查处", "处罚", "禁止", "暂停",
    "取消", "降低", "减少", "压缩", "淘汰", "退出",
]

# ══════════════════════════════════════════════════════════════════════════════
# Step 1: 关键词密度因子
# ══════════════════════════════════════════════════════════════════════════════


def extract_keyword_factors(items: list[dict]) -> dict[str, float]:
    """从单条新闻提取关键词密度因子。"""
    title = items[0].get("title", "") if items else ""
    content = " ".join(it.get("content", "") for it in items)
    text = title + " " + content

    factors: dict[str, float] = {}

    # 政策类型命中
    for name, keywords in POLICY_KEYWORDS.items():
        hits = sum(1 for kw in keywords if kw in text)
        factors[f"kw_{name}_hits"] = float(hits)

    # 情绪关键词
    bull_hits = sum(1 for kw in BULLISH_KEYWORDS if kw in text)
    bear_hits = sum(1 for kw in BEARISH_KEYWORDS if kw in text)
    factors["kw_bullish_hits"] = float(bull_hits)
    factors["kw_bearish_hits"] = float(bear_hits)
    total = bull_hits + bear_hits
    factors["kw_sentiment_ratio"] = bull_hits / total if total > 0 else 0.5

    # 文本长度因子
    factors["content_length"] = float(len(text))
    factors["item_count"] = float(len(items))

    return factors


def build_keyword_factors(start: str, end: str) -> pd.DataFrame:
    """构建每日关键词因子。"""
    start_dt = date.fromisoformat(start)
    end_dt = date.fromisoformat(end)
    rows = []

    # 扫描 cctv + news 两个目录
    for subdir in ("cctv", "news"):
        for f in sorted((SIGNAL_DIR / subdir).glob("*.json")):
            if not f.stem[0:4].isdigit():
                continue
            file_date = date.fromisoformat(f.stem)
            if file_date < start_dt or file_date > end_dt:
                continue

            data = json.loads(f.read_text(encoding="utf-8"))
            items = data.get("items", [])
            if not items:
                continue

            factors = extract_keyword_factors(items)
            factors["date"] = file_date.isoformat()
            rows.append(factors)

    if not rows:
        return pd.DataFrame()

    df = pd.DataFrame(rows)
    df = df.sort_values("date").reset_index(drop=True)
    log.info("关键词因子: %d天, %d列", len(df), len(df.columns))
    return df


# ══════════════════════════════════════════════════════════════════════════════
# Step 2: 保存 sector_impacts / duration / speed
# ══════════════════════════════════════════════════════════════════════════════


def enrich_factor_daily(start: str, end: str) -> int:
    """已废弃：新提取框架(core/extraction)已处理sector_impacts和duration。"""
    log.info("enrich_factor_daily 已废弃，新提取框架已处理")
    return 0


# ══════════════════════════════════════════════════════════════════════════════
# Step 3: 跨日模式因子
# ══════════════════════════════════════════════════════════════════════════════


def compute_cross_day_factors(daily_df: pd.DataFrame) -> pd.DataFrame:
    """计算跨日模式因子。

    输入: 每日因子 DataFrame（含 date 列）
    输出: 新增列的 DataFrame
    """
    if daily_df.empty:
        return daily_df

    df = daily_df.copy()
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date")

    # 政策加速度（real_count 的变化率）
    if "policy_real_count" in df.columns:
        df["policy_acceleration"] = df["policy_real_count"].diff()

    # 政策综合分动量
    if "policy_composite_score" in df.columns:
        df["composite_momentum_7d"] = df["policy_composite_score"].rolling(7, min_periods=1).mean().diff()

    # 行业集中度（当日活跃行业数的倒数）
    if "active_sectors" in df.columns:
        df["sector_count"] = df["active_sectors"].apply(
            lambda x: len(str(x).split("|")) if pd.notna(x) and str(x).strip() else 0
        )
        df["sector_concentration"] = 1.0 / df["sector_count"].clip(lower=1)

    # 政策持续性（连续有真政策的天数）
    if "policy_real_count" in df.columns:
        has_real = (df["policy_real_count"] > 0).astype(int)
        streak = 0
        streaks = []
        for v in has_real:
            if v:
                streak += 1
            else:
                streak = 0
            streaks.append(streak)
        df["policy_streak"] = streaks

    # 7日滚动标准差（政策波动性）
    if "policy_total_score" in df.columns:
        df["score_volatility_7d"] = df["policy_total_score"].rolling(7, min_periods=1).std()

    # 真假政策比率
    if "policy_real_count" in df.columns and "policy_fake_count" in df.columns:
        total = df["policy_real_count"] + df["policy_fake_count"]
        df["real_fake_ratio"] = df["policy_real_count"] / total.clip(lower=1)

    return df


# ══════════════════════════════════════════════════════════════════════════════
# Step 4: 行业轮动因子
# ══════════════════════════════════════════════════════════════════════════════


def compute_sector_rotation(start: str, end: str) -> pd.DataFrame:
    """计算行业轮动因子。

    输出: 每日每个行业的出现次数、连续出现天数、新出现标记。
    """
    start_dt = date.fromisoformat(start)
    end_dt = date.fromisoformat(end)

    # 收集每日行业
    daily_sectors: dict[date, set[str]] = {}
    for f in sorted(FACTOR_DIR.glob("*.json")):
        if not f.stem[0:4].isdigit():
            continue
        file_date = date.fromisoformat(f.stem)
        if file_date < start_dt or file_date > end_dt:
            continue

        data = json.loads(f.read_text(encoding="utf-8"))
        sectors = set()
        for it in data.get("items", []):
            sectors.update(it.get("sectors", []))
        active = data.get("active_sectors", "")
        if active:
            sectors.update(s.strip() for s in str(active).split("|") if s.strip())
        daily_sectors[file_date] = sectors

    if not daily_sectors:
        return pd.DataFrame()

    # 计算每个行业的轮动指标
    all_sectors: set[str] = set()
    for secs in daily_sectors.values():
        all_sectors.update(secs)

    rows = []
    dates = sorted(daily_sectors.keys())
    prev_sectors: set[str] = set()
    streak: dict[str, int] = defaultdict(int)

    for dt in dates:
        today = daily_sectors[dt]
        for sector in all_sectors:
            if sector in today:
                streak[sector] += 1
            else:
                streak[sector] = 0

        for sector in all_sectors:
            rows.append({
                "date": dt.isoformat(),
                "sector": sector,
                "present": 1 if sector in today else 0,
                "streak": streak[sector],
                "is_new": 1 if sector in today and sector not in prev_sectors else 0,
            })

        prev_sectors = today

    df = pd.DataFrame(rows)
    log.info("行业轮动: %d行业, %d天", len(all_sectors), len(dates))
    return df


# ══════════════════════════════════════════════════════════════════════════════
# Step 5: 聚合月度因子
# ══════════════════════════════════════════════════════════════════════════════


def aggregate_monthly_factors(daily_df: pd.DataFrame) -> pd.DataFrame:
    """将日频因子聚合为月频。"""
    if daily_df.empty:
        return daily_df

    df = daily_df.copy()
    df["date"] = pd.to_datetime(df["date"])
    df["month"] = df["date"].dt.to_period("M")

    # 数值列聚合
    numeric_cols = df.select_dtypes(include=[np.number]).columns.tolist()
    if "month" in numeric_cols:
        numeric_cols.remove("month")

    monthly = df.groupby("month")[numeric_cols].agg(["mean", "std", "max", "sum"])
    monthly.columns = [f"{col}_{agg}" for col, agg in monthly.columns]
    monthly = monthly.reset_index()
    monthly["month"] = monthly["month"].astype(str)

    log.info("月度因子: %d月, %d列", len(monthly), len(monthly.columns))
    return monthly


# ══════════════════════════════════════════════════════════════════════════════
# 主流程
# ══════════════════════════════════════════════════════════════════════════════


def main() -> None:
    parser = argparse.ArgumentParser(description="挖掘政策信号额外因子")
    parser.add_argument("--start", type=str, default="2025-12-31")
    parser.add_argument("--end", type=str, default="2026-06-30")
    parser.add_argument("--keywords-only", action="store_true", help="只提取关键词因子")
    parser.add_argument("--skip-llm", action="store_true", help="跳过LLM补存")
    args = parser.parse_args()

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # Step 1: 关键词因子
    log.info("=== Step 1: 关键词因子 ===")
    kw_df = build_keyword_factors(args.start, args.end)
    if not kw_df.empty:
        kw_path = OUTPUT_DIR / "keyword_factors_daily.csv"
        kw_df.to_csv(kw_path, index=False, encoding="utf-8-sig")
        log.info("保存: %s", kw_path)

        # 聚合月度
        kw_monthly = aggregate_monthly_factors(kw_df)
        if not kw_monthly.empty:
            kw_monthly_path = OUTPUT_DIR / "keyword_factors_monthly.csv"
            kw_monthly.to_csv(kw_monthly_path, index=False, encoding="utf-8-sig")
            log.info("保存: %s", kw_monthly_path)

    if args.keywords_only:
        log.info("完成（仅关键词）")
        return

    # Step 2: 补存 sector_impacts / duration
    if not args.skip_llm:
        log.info("=== Step 2: 补存 sector_impacts + duration ===")
        enrich_factor_daily(args.start, args.end)

    # Step 3: 跨日模式因子
    log.info("=== Step 3: 跨日模式因子 ===")
    rows = []
    for f in sorted(FACTOR_DIR.glob("*.json")):
        if not f.stem[0:4].isdigit():
            continue
        data = json.loads(f.read_text(encoding="utf-8"))
        p = data.get("policy", {})
        # 新格式优先，旧格式兜底
        row = {
            "date": data.get("date", f.stem),
            "policy_total_score": p.get("composite", data.get("policy_total_score", 0)),
            "policy_composite_score": p.get("composite", data.get("policy_composite_score", 0)),
            "policy_real_count": p.get("count", data.get("policy_real_count", 0)),
            "policy_fake_count": data.get("policy_fake_count", 0),
            "active_sectors": "|".join(p.get("sectors", {}).keys()) if p.get("sectors") else data.get("active_sectors", ""),
        }
        rows.append(row)

    if rows:
        daily_df = pd.DataFrame(rows)
        daily_df = compute_cross_day_factors(daily_df)
        cross_path = OUTPUT_DIR / "cross_day_factors.csv"
        daily_df.to_csv(cross_path, index=False, encoding="utf-8-sig")
        log.info("保存: %s", cross_path)

        # 聚合月度
        cross_monthly = aggregate_monthly_factors(daily_df)
        if not cross_monthly.empty:
            cross_monthly_path = OUTPUT_DIR / "cross_day_factors_monthly.csv"
            cross_monthly.to_csv(cross_monthly_path, index=False, encoding="utf-8-sig")
            log.info("保存: %s", cross_monthly_path)

    # Step 4: 行业轮动因子
    log.info("=== Step 4: 行业轮动因子 ===")
    rotation_df = compute_sector_rotation(args.start, args.end)
    if not rotation_df.empty:
        rotation_path = OUTPUT_DIR / "sector_rotation_daily.csv"
        rotation_df.to_csv(rotation_path, index=False, encoding="utf-8-sig")
        log.info("保存: %s", rotation_path)

    log.info("=== 完成 ===")


if __name__ == "__main__":
    main()
