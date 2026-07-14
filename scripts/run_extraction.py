"""提取框架CLI入口。

用法:
    python scripts/run_extraction.py                          # 全量当日
    python scripts/run_extraction.py --type yjbb              # 单类型当日
    python scripts/run_extraction.py --date 2026-06-30        # 指定日期
    python scripts/run_extraction.py --backfill               # 回填全部
    python scripts/run_extraction.py --backfill --start 2025-04-29 --end 2026-06-30
    python scripts/run_extraction.py --backfill --type policy  # 只回填policy
    python scripts/run_extraction.py --skip-llm               # 跳过LLM提取器
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import date, timedelta
from pathlib import Path

# 默认使用 SiliconFlow GLM-4
os.environ.setdefault("LLM_PROVIDER", "openai")
os.environ.setdefault("LLM_BASE_URL", "https://api.siliconflow.cn/v1")
os.environ.setdefault("LLM_MODEL", "THUDM/GLM-4-9B-0414")

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.extraction import backfill, extract_all, extract_by_type

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description="提取框架CLI")
    parser.add_argument("--type", type=str, help="提取类型: yjbb,yjyg,notices,report,policy")
    parser.add_argument("--date", type=str, help="目标日期 YYYY-MM-DD")
    parser.add_argument("--backfill", action="store_true", help="回填模式")
    parser.add_argument("--start", type=str, help="回填起始日期")
    parser.add_argument("--end", type=str, help="回填结束日期")
    parser.add_argument("--skip-llm", action="store_true", help="跳过LLM提取器")
    args = parser.parse_args()

    if args.type:
        from core.extraction import _get_extractors
        valid = list(_get_extractors().keys())
        if args.type not in valid:
            log.error("未知类型: %s (可选: %s)", args.type, valid)
            sys.exit(1)

    if args.backfill:
        start = date.fromisoformat(args.start) if args.start else date(2025, 4, 29)
        end = date.fromisoformat(args.end) if args.end else date.today()
        log.info("回填 %s → %s (type=%s, skip_llm=%s)", start, end, args.type, args.skip_llm)
        results = backfill(start, end, type_name=args.type, skip_llm=args.skip_llm)
        log.info("回填完成: %d 天", len(results))
        return

    target = date.fromisoformat(args.date) if args.date else date.today()

    if args.type:
        result = extract_by_type(args.type, target)
    else:
        result = extract_all(target, skip_llm=args.skip_llm)

    log.info("结果:\n%s", json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
