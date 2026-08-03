"""批量LLM评分：读取news/raw → 用ollama gemma4多数票评分 → 写入factor/daily/。

用法:
    python scripts/batch_llm_score.py              # 全量
    python scripts/batch_llm_score.py --days 30    # 最近30天
    python scripts/batch_llm_score.py --start 2026-01-01 --end 2026-03-31
    python scripts/batch_llm_score.py --skip-existing  # 跳过已有LLM结果的
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import date, timedelta
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

os.environ.setdefault("LLM_PROVIDER", "ollama")

from core.config import DATA_DIR
from tools.policy_mine import (
    aggregate_daily,
    llm_analyze_with_votes,
)

RAW_NEWS_DIR = DATA_DIR / "news" / "raw"
DAILY_FACTOR_DIR = DATA_DIR / "factor" / "daily"

# Legacy aliases
POLICY_DIR = DAILY_FACTOR_DIR
SIGNAL_POLICY_DIR = RAW_NEWS_DIR


def process_day(target: date, skip_existing: bool = False) -> dict | None:
    """处理单天：读raw → LLM评分 → 保存。"""
    out_path = POLICY_DIR / f"{target.isoformat()}.json"

    if skip_existing and out_path.exists():
        try:
            data = json.loads(out_path.read_text("utf-8"))
            if "policy_total_score" in data:
                return None  # 已有
        except Exception as e:
            log.debug("已有政策数据读取失败: %s", e)

    signal_path = SIGNAL_POLICY_DIR / f"{target.isoformat()}.json"
    if not signal_path.exists():
        return None

    try:
        raw = json.loads(signal_path.read_text("utf-8"))
    except Exception:
        return None

    items = raw.get("items", [])
    if not items:
        return None

    # LLM多数票评分（仅新闻，不含研报）
    analyzed = llm_analyze_with_votes(items)

    # 聚合（仅新闻）
    agg = aggregate_daily(analyzed)

    result: dict[str, object] = {"date": target.isoformat()}
    result.update(agg)

    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="批量LLM评分(ollama gemma4)")
    parser.add_argument("--days", type=int, default=0, help="最近N天(0=全量)")
    parser.add_argument("--start", type=str, help="起始日期")
    parser.add_argument("--end", type=str, help="结束日期")
    parser.add_argument("--skip-existing", action="store_true", help="跳过已有LLM结果")
    args = parser.parse_args()

    POLICY_DIR.mkdir(parents=True, exist_ok=True)

    if args.start and args.end:
        start = date.fromisoformat(args.start)
        end = date.fromisoformat(args.end)
    elif args.days > 0:
        end = date.today()
        start = end - timedelta(days=args.days)
    else:
        start = date(2025, 12, 31)
        end = date.today()

    total_days = (end - start).days + 1
    log.info("批量LLM评分: %s ~ %s (%d天)", start, end, total_days)
    log.info("Provider: ollama gemma4:e2b-it-qat  投票: 3轮")

    processed = 0
    skipped = 0
    errors = 0
    current = start

    while current <= end:
        try:
            result = process_day(current, skip_existing=args.skip_existing)
            if result is None:
                skipped += 1
            else:
                processed += 1
                real = result.get("policy_real_count", 0)
                score = result.get("policy_total_score", 0)
                log.info("  [%d] %s: real=%d score=%.1f", processed, current, real, score)
        except Exception as e:
            errors += 1
            log.warning("  [ERR] %s: %s", current, e)

        current += timedelta(days=1)

    log.info("[OK] 处理: %d  跳过: %d  错误: %d", processed, skipped, errors)


if __name__ == "__main__":
    main()
