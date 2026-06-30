"""盘中增量更新：中午跑一轮，拿上午新数据，更新所有因子。

执行顺序：
1. 拉取最新新闻（增量）
2. 政策因子LLM分析
3. 拉取最新研报（增量）
4. 研报因子量化（热力+动量+密度）
5. 拉取最新行情（增量）
6. 行情因子挖掘
7. 输出因子变化摘要

用法：
    python scripts/midday_update.py
    python scripts/midday_update.py --skip-market  # 跳过行情（加速）
"""

from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

FACTOR_DIR = DATA_DIR / "factor" / "daily"


def _run(cmd: list[str], desc: str, timeout: int = 300) -> bool:
    """执行子命令，返回是否成功。"""
    log.info("▸ %s", desc)
    try:
        result = subprocess.run(
            cmd, cwd=str(_ROOT), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
        )
        if result.returncode != 0:
            log.warning("  ✗ 失败 (code=%d)", result.returncode)
            if result.stderr:
                for line in result.stderr.strip().split("\n")[-3:]:
                    log.warning("    %s", line[:120])
            return False
        # 打印最后几行输出
        for line in result.stdout.strip().split("\n")[-3:]:
            log.info("  %s", line[:120])
        return True
    except subprocess.TimeoutExpired:
        log.warning("  ✗ 超时 (%ds)", timeout)
        return False
    except Exception as e:
        log.warning("  ✗ 异常: %s", e)
        return False


def load_factor_snapshot() -> dict[str, dict[str, object]]:
    """加载当前因子快照（用于对比变化）。"""
    today = date.today().isoformat()
    snapshot: dict[str, dict[str, object]] = {}

    # 政策（平铺格式，date在第一位）
    f = FACTOR_DIR / f"{today}.json"
    if f.exists():
        d = json.loads(f.read_text("utf-8"))
        snapshot["policy"] = {k: v for k, v in d.items()
                              if k != "date" and isinstance(v, (int, float))}

    # 研报热力
    f = FACTOR_DIR / "report_heat" / f"{today}.json"
    if f.exists():
        d = json.loads(f.read_text("utf-8"))
        snapshot["report_heat"] = {k: v for k, v in d.items()
                                   if k != "date" and isinstance(v, (int, float))}

    # 评级动量
    f = FACTOR_DIR / "report_momentum" / f"{today}.json"
    if f.exists():
        d = json.loads(f.read_text("utf-8"))
        snapshot["report_momentum"] = {k: v for k, v in d.items()
                                       if k != "date" and isinstance(v, (int, float))}

    # 市场
    f = FACTOR_DIR / "market" / f"{today}.json"
    if f.exists():
        d = json.loads(f.read_text("utf-8"))
        snapshot["market"] = {k: v for k, v in d.items()
                              if k != "date" and isinstance(v, (int, float))}

    return snapshot


def diff_snapshot(
    before: dict[str, dict[str, object]],
    after: dict[str, dict[str, object]],
) -> list[str]:
    """对比因子变化，返回变化描述列表。"""
    changes: list[str] = []
    for source in after:
        old = before.get(source, {})
        new = after[source]
        for k, v in new.items():
            ov = old.get(k)
            if ov is None:
                changes.append(f"  {source}.{k}: 新增 = {v}")
            elif isinstance(v, (int, float)) and isinstance(ov, (int, float)):
                if abs(v - ov) > 1e-6:
                    changes.append(f"  {source}.{k}: {ov} → {v}")
    return changes


def main() -> None:
    parser = argparse.ArgumentParser(description="盘中增量更新")
    parser.add_argument("--skip-market", action="store_true", help="跳过行情更新")
    parser.add_argument("--skip-llm", action="store_true", help="跳过LLM分析（加速）")
    args = parser.parse_args()

    t0 = datetime.now()
    today = date.today().isoformat()
    log.info("盘中增量更新 %s", today)
    log.info("=" * 50)

    # 快照：更新前
    before = load_factor_snapshot()

    steps_ok = 0
    steps_fail = 0

    # 1. 拉取新闻
    if _run(["python", "tools/news_fetch.py", "daily"], "拉取新闻", timeout=120):
        steps_ok += 1
    else:
        steps_fail += 1

    # 2. 政策因子LLM分析
    if not args.skip_llm:
        if _run(["python", "tools/policy_mine.py"], "政策因子LLM分析", timeout=120):
            steps_ok += 1
        else:
            steps_fail += 1
    else:
        log.info("▸ 跳过LLM分析")

    # 3. 拉取研报
    if _run(["python", "scripts/report_fetch.py", "--days", "1"], "拉取研报", timeout=180):
        steps_ok += 1
    else:
        steps_fail += 1

    # 4. 研报因子量化
    if _run(["python", "scripts/report_mine.py"], "研报因子量化", timeout=120):
        steps_ok += 1
    else:
        steps_fail += 1

    # 5. 行情更新
    if not args.skip_market:
        if _run(["python", "scripts/market_fetch.py", "--days", "1", "--min-reports", "3"],
                "拉取行情", timeout=300):
            steps_ok += 1
        else:
            steps_fail += 1

        if _run(["python", "scripts/market_mine.py"], "行情因子挖掘", timeout=120):
            steps_ok += 1
        else:
            steps_fail += 1
    else:
        log.info("▸ 跳过行情更新")

    # 快照：更新后
    after = load_factor_snapshot()

    # 输出摘要
    elapsed = (datetime.now() - t0).total_seconds()
    log.info("\n%s", "=" * 50)
    log.info("完成: %d成功 / %d失败, 耗时%.0fs", steps_ok, steps_fail, elapsed)

    # 因子变化
    changes = diff_snapshot(before, after)
    if changes:
        log.info("\n因子变化:")
        for c in changes:
            log.info(c)
    else:
        log.info("\n因子无变化（数据未更新）")

    # 当前因子值
    log.info("\n当前因子值:")
    for source, factors in after.items():
        log.info("  [%s] %d因子", source, len(factors))
        for k, v in factors.items():
            if isinstance(v, float):
                log.info("    %s: %+.4f", k, v)
            elif isinstance(v, int):
                log.info("    %s: %d", k, v)


if __name__ == "__main__":
    main()
