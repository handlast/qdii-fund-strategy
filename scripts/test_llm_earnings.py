"""测试 GLM-4-9B-0414 对业绩报告的评分能力。

加载30天 yjbb+yjyg 原始数据，发给LLM批量评分，对比规则评分。

用法：
    python scripts/test_llm_earnings.py                    # 最近30天
    python scripts/test_llm_earnings.py --days 7           # 最近7天
    python scripts/test_llm_earnings.py --model THUDM/GLM-4-9B-0414
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.llm_provider import chat

YJBB_DIR = DATA_DIR / "raw" / "signal" / "yjbb"
YJYG_DIR = DATA_DIR / "raw" / "signal" / "yjyg"

SYSTEM_PROMPT = """你是A股业绩分析师。对每条业绩报告评 -3 ~ +3 分。

标准：+3(扭亏/利润>100%) +2(利润50-100%) +1(利润10-50%) 0(续盈/不确定) -1(利润-10~0%) -2(利润-50~-10%) -3(首亏/亏损扩大)

只输出JSON数组，不要任何解释。每条: {"stock_code":"代码","llm_score":分数,"llm_reason":"理由(5字内)"}"""


def load_raw_items(days: int) -> list[dict]:
    """加载最近N天的 yjbb+yjyg 原始数据。"""
    today = datetime.now()
    items: list[dict] = []
    days_found = 0

    for i in range(days):
        dt = today - timedelta(days=i)
        date_str = dt.strftime("%Y-%m-%d")

        for src_dir, src_name in [(YJBB_DIR, "业绩报表"), (YJYG_DIR, "业绩预告")]:
            fpath = src_dir / f"{date_str}.json"
            if not fpath.exists():
                continue
            try:
                data = json.loads(fpath.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(data, list):
                continue
            for it in data:
                it["_date"] = date_str
                it["_source"] = src_name
            items.extend(data)
            days_found += 1

    return items, days_found


def build_user_prompt(items: list[dict]) -> str:
    """构建用户 prompt（精简版）。"""
    lines: list[str] = []
    for it in items:
        code = it.get("stock_code", "")
        name = it.get("stock_name", "")
        source = it.get("_source", "")

        if source == "业绩报表":
            profit = it.get("profit_yoy", 0) or 0
            rev = it.get("revenue_yoy", 0) or 0
            lines.append(f"{code} {name}: 利润同比{profit:.0f}% 营收同比{rev:.0f}%")
        else:
            change = it.get("change_pct", 0) or 0
            pred = it.get("pred_type", "")
            reason = (it.get("reason", "") or "")[:60]
            if change != 0:
                lines.append(f"{code} {name}: {pred} 变动{change:.0f}% {reason}")
            else:
                lines.append(f"{code} {name}: {pred} {reason}")

    return "\n".join(lines)


def rule_score_yjbb(it: dict) -> int:
    """规则评分（业绩报表）。"""
    profit = it.get("profit_yoy", 0) or 0
    if profit > 100:
        return 3
    if profit > 50:
        return 2
    if profit > 10:
        return 1
    if profit > -10:
        return 0
    if profit > -50:
        return -1
    return -2


def rule_score_yjyg(it: dict) -> int:
    """规则评分（业绩预告）。"""
    pred = it.get("pred_type", "")
    change = it.get("change_pct", 0) or 0
    if pred in ("扭亏", "预增") and change > 100:
        return 3
    if pred in ("扭亏", "预增"):
        return 2
    if pred in ("略增", "续盈"):
        return 1
    if pred in ("不确定", "续亏"):
        return 0
    if pred in ("略减",):
        return -1
    if pred in ("预减", "首亏"):
        return -2
    return -1


def main() -> None:
    parser = argparse.ArgumentParser(description="测试LLM业绩评分")
    parser.add_argument("--days", type=int, default=30, help="加载天数")
    parser.add_argument("--batch-size", type=int, default=20, help="每批评测数")
    parser.add_argument("--model", type=str, default=None, help="模型覆盖")
    args = parser.parse_args()

    print(f"=== 加载最近 {args.days} 天数据 ===")
    items, days_found = load_raw_items(args.days)
    print(f"找到 {days_found} 天数据, 共 {len(items)} 条报告")

    if not items:
        print("无数据，退出")
        return

    # 统计
    yjbb_count = sum(1 for it in items if it["_source"] == "业绩报表")
    yjyg_count = sum(1 for it in items if it["_source"] == "业绩预告")
    print(f"  业绩报表: {yjbb_count} 条")
    print(f"  业绩预告: {yjyg_count} 条")

    # 规则评分
    for it in items:
        if it["_source"] == "业绩报表":
            it["rule_score"] = rule_score_yjbb(it)
        else:
            it["rule_score"] = rule_score_yjyg(it)

    # 批量 LLM 评分
    print(f"\n=== LLM 评分 (batch_size={args.batch_size}) ===")
    model = args.model or "THUDM/GLM-4-9B-0414"
    print(f"模型: {model}")

    # 去重：同 stock_code 只发一条给 LLM，结果回填到所有条目
    seen_codes: set[str] = set()
    unique_items: list[dict] = []
    code_to_indices: dict[str, list[int]] = {}
    for i, it in enumerate(items):
        code = it["stock_code"]
        if code not in code_to_indices:
            code_to_indices[code] = []
            unique_items.append(it)
        code_to_indices[code].append(i)

    print(f"去重: {len(items)} 条 → {len(unique_items)} 只股票")

    llm_scores: dict[int, dict] = {}
    total_batches = (len(unique_items) + args.batch_size - 1) // args.batch_size

    for batch_idx in range(total_batches):
        start = batch_idx * args.batch_size
        end = min(start + args.batch_size, len(unique_items))
        batch = unique_items[start:end]

        prompt = build_user_prompt(batch)
        t0 = time.time()

        try:
            resp = chat(SYSTEM_PROMPT, prompt, model=model, temperature=0.0, top_p=1.0)
        except Exception as e:
            print(f"  batch {batch_idx+1}/{total_batches}: ERROR - {e}")
            continue

        elapsed = time.time() - t0

        # 解析 JSON
        try:
            text = resp.strip()
            if "```" in text:
                text = text.split("```")[1]
                if text.startswith("json"):
                    text = text[4:]
            # 尝试修复截断的JSON
            text = text.strip()
            if not text.endswith("]"):
                # 找最后一个完整的 }
                last_brace = text.rfind("}")
                if last_brace > 0:
                    text = text[:last_brace + 1] + "]"
            results = json.loads(text)
            if isinstance(results, dict):
                results = [results]
        except (json.JSONDecodeError, IndexError):
            print(f"  batch {batch_idx+1}/{total_batches}: JSON解析失败, resp={resp[:200]}")
            continue

        for r in results:
            code = r.get("stock_code", "")
            if code in code_to_indices:
                for idx in code_to_indices[code]:
                    llm_scores[idx] = r

        print(f"  batch {batch_idx+1}/{total_batches}: {len(results)} scores, {elapsed:.1f}s")

    # 对比
    print(f"\n=== 对比结果 ===")
    print(f"{'代码':<8} {'名称':<10} {'来源':<6} {'规则':>4} {'LLM':>4} {'差异':>4}  LLM理由")
    print("-" * 90)

    match_count = 0
    diff_count = 0
    for i, it in enumerate(items):
        rule = it["rule_score"]
        llm_info = llm_scores.get(i, {})
        llm = llm_info.get("llm_score", "?")
        reason = llm_info.get("llm_reason", "")

        diff = ""
        if isinstance(llm, int):
            d = llm - rule
            if abs(d) <= 1:
                match_count += 1
            else:
                diff_count += 1
            diff = f"{d:+d}"

        print(f"{it['stock_code']:<8} {it['stock_name']:<10} {it['_source']:<6} {rule:>+4} {str(llm):>4} {diff:>4}  {reason[:40]}")

    print(f"\n=== 统计 ===")
    total_scored = len(llm_scores)
    print(f"LLM评分成功: {total_scored}/{len(items)}")
    print(f"与规则一致(|diff|<=1): {match_count}")
    print(f"与规则差异大(|diff|>1): {diff_count}")


if __name__ == "__main__":
    main()
