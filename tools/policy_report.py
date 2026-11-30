"""每日政策报告生成器。

输出Markdown格式的决策辅助报告：
- 政策信号得分（五维评分）
- 活跃行业
- 动态池基金推荐
- 宏观交叉验证

用法：
    python tools/policy_report.py                    # 今日报告
    python tools/policy_report.py --date 2026-06-28  # 指定日期
    python tools/policy_report.py --save             # 保存到 reports/ 目录
"""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

import io
import json
import sys
from datetime import date
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR

DAILY_FACTOR_DIR = DATA_DIR / "factor" / "daily"
DYNAMIC_POOL_FILE = DAILY_FACTOR_DIR / "dynamic_pool.json"
UNIVERSE_FILE = DATA_DIR / "historical" / "funds_universe.csv"
REPORTS_DIR = _ROOT / "reports"

# Legacy alias
POLICY_DIR = DAILY_FACTOR_DIR


def load_policy_data(target_date: str | None = None) -> dict | None:
    """加载政策信号JSON。"""
    if target_date:
        f = POLICY_DIR / f"{target_date}.json"
        if f.exists():
            return json.loads(f.read_text(encoding="utf-8"))
        return None

    # 取最新
    files = sorted(f for f in POLICY_DIR.glob("*.json") if f.stem[0:4].isdigit())
    if not files:
        return None
    return json.loads(files[-1].read_text(encoding="utf-8"))


def load_dynamic_pool() -> list[str]:
    if not DYNAMIC_POOL_FILE.exists():
        return []
    try:
        data = json.loads(DYNAMIC_POOL_FILE.read_text(encoding="utf-8"))
        return data.get("codes", [])
    except Exception as e:
        log.debug("动态池加载失败: %s", e)
        return []


def load_fund_names() -> dict[str, str]:
    if not UNIVERSE_FILE.exists():
        return {}
    import pandas as pd
    df = pd.read_csv(UNIVERSE_FILE)
    return {str(row["code"]).zfill(6): str(row["name"]) for _, row in df.iterrows()}


def format_score_bar(score: float, max_score: float = 10.0) -> str:
    """生成ASCII分数条。"""
    filled = int(min(score / max_score * 10, 10))
    return "█" * filled + "░" * (10 - filled)


def generate_report(target_date: str | None = None, save: bool = False) -> str:
    """生成Markdown报告。"""
    data = load_policy_data(target_date)
    if data is None:
        return "# 政策信号报告\n\n无政策信号数据。请先运行 `python tools/policy_mine.py`\n"

    report_date = data.get("date", "unknown")
    # 从news/raw读取详细信号（因子文件只有聚合值）
    raw_path = DATA_DIR / "news" / "raw" / f"{report_date}.json"
    raw_data = json.loads(raw_path.read_text("utf-8")) if raw_path.exists() else {}
    items = [
        item for item in raw_data.get("items", [])
        if item.get("source") != "研报聚合"
    ]
    dynamic_codes = load_dynamic_pool()
    fund_names = load_fund_names()

    lines = [
        f"# 政策信号日报 — {report_date}",
        "",
        f"> 信号数量: {len(items)} | LLM调用: {data.get('llm_calls', 0)} 次",
        "",
        "---",
        "",
        "## 一、信号总览",
        "",
        f"| 指标 | 值 |",
        f"|---|---|",
        f"| 总分 | {data.get('policy_total_score', 0):.1f} |",
        f"| 综合分 | {data.get('policy_composite_score', 0):.1f} |",
        f"| 真政策 | {data.get('policy_real_count', 0)} 条 |",
        f"| 假政策 | {data.get('policy_fake_count', 0)} 条 |",
        f"| 活跃行业 | {data.get('active_sectors', '')} |",
        "",
    ]

    # 每条信号详情
    if items:
        lines.append("## 二、信号详情")
        lines.append("")
        for i, item in enumerate(items, 1):
            cls = item.get("classification", "unknown")
            cls_icon = {"confirmed_real": "✅", "likely_real": "🟢", "gray_zone": "🟡",
                        "likely_fake": "🟠", "confirmed_fake": "❌"}.get(cls, "❓")

            lines.append(f"### {i}. {cls_icon} {item.get('title', 'N/A')[:60]}")
            lines.append("")
            lines.append(f"- **来源**: {item.get('source', 'N/A')}")
            lines.append(f"- **分类**: {cls}")
            lines.append(f"- **总分**: {item.get('adjusted_score', 0):.1f}")

            # 方向
            direction = item.get("direction", "positive")
            if direction == "negative":
                lines.append(f"- **方向**: ⚠利空")
            elif direction == "neutral":
                lines.append(f"- **方向**: 中性")

            sectors = item.get("sectors", [])
            if sectors:
                lines.append(f"- **行业**: {', '.join(sectors)}")

            reason = item.get("classify_reason", "")
            if reason:
                lines.append(f"- **判定理由**: {reason}")

            lines.append("")

    # 动态池
    lines.append("## 三、动态政策红利池")
    lines.append("")

    if dynamic_codes:
        lines.append(f"当前 **{len(dynamic_codes)}** 只基金：")
        lines.append("")
        lines.append("| 代码 | 名称 | 行业 |")
        lines.append("|---|---|---|")

        # 提取活跃行业
        active_sectors: set[str] = set()
        for item in items:
            if item.get("classification") in ("confirmed_real", "likely_real"):
                active_sectors.update(item.get("sectors", []))
            elif item.get("classification") == "gray_zone" and item.get("llm_verdict") == "真政策":
                active_sectors.update(item.get("sectors", []))

        for code in dynamic_codes:
            name = fund_names.get(code, "?")
            # 简单行业判断
            sector = "?"
            from tools.dynamic_pool import classify_fund_sector
            sector = classify_fund_sector(name) or "?"
            lines.append(f"| {code} | {name} | {sector} |")

        lines.append("")
        if active_sectors:
            lines.append(f"**活跃行业**: {', '.join(sorted(active_sectors))}")
        else:
            lines.append("**活跃行业**: 无明确信号（全池模式）")
    else:
        lines.append("无动态池数据。运行 `python tools/dynamic_pool.py` 生成。")

    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## 四、宏观交叉验证")
    lines.append("")

    # 从policy JSON读取宏观数据
    macro_notes = []
    for item in items:
        reason = item.get("classify_reason", "")
        if "财政收入" in reason or "LPR" in reason or "信贷" in reason:
            macro_notes.append(reason)
    if macro_notes:
        for note in macro_notes:
            lines.append(f"- {note}")
    else:
        lines.append("- 无宏观交叉验证数据")

    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append(f"*报告由 policy_report.py 自动生成*")

    report = "\n".join(lines)

    # 保存
    if save:
        REPORTS_DIR.mkdir(exist_ok=True)
        out_file = REPORTS_DIR / f"policy_report_{report_date}.md"
        out_file.write_text(report, encoding="utf-8")
        print(f"保存: {out_file}")

    return report


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", type=str, help="指定日期 YYYY-MM-DD")
    parser.add_argument("--save", action="store_true", help="保存到reports/目录")
    args = parser.parse_args()

    report = generate_report(args.date, args.save)
    print(report)


if __name__ == "__main__":
    main()
