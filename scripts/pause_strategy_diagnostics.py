from __future__ import annotations

import csv
import math
import statistics
import sys
from pathlib import Path


try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


BASE_DIR = Path(__file__).resolve().parent.parent
RESULTS_DIR = BASE_DIR / "results"

FUNDS = [
    {
        "code": "012922",
        "name": "易方达全球精选混合",
        "prefix": "yfd_global_growth_c",
    },
    {
        "code": "021842",
        "name": "国富全球科技互联混合",
        "prefix": "guofu_global_tech",
    },
]


def parse_float(value: object, default: float = math.nan) -> float:
    try:
        if value is None or str(value).strip() == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def pct(value: float) -> str:
    if math.isnan(value):
        return ""
    return f"{value:.2%}"


def num(value: float) -> str:
    if math.isnan(value):
        return ""
    if abs(value - round(value)) < 1e-9:
        return f"{value:.0f}"
    return f"{value:.2f}"


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        raise FileNotFoundError(f"缺少文件: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def streak_lengths(flags: list[bool]) -> list[int]:
    out = []
    current = 0
    for flag in flags:
        if flag:
            current += 1
        elif current:
            out.append(current)
            current = 0
    if current:
        out.append(current)
    return out


def state_stats(rows: list[dict[str, str]]) -> dict[str, object]:
    states = [str(row.get("暂停状态", "")).strip() for row in rows]
    amounts = [parse_float(row.get("建议金额_低分暂停动态"), default=math.nan) for row in rows]
    scores = [
        parse_float(row.get("执行评分_滞后", row.get("execution_score")), default=math.nan)
        for row in rows
    ]
    paused = [
        state == "暂停" or amount == 0.0
        for state, amount in zip(states, amounts)
    ]
    min_amount = [
        state == "最低额" and amount > 0.0
        for state, amount in zip(states, amounts)
    ]
    normal = [state == "正常动态" for state in states]
    streaks = streak_lengths(paused)
    paused_scores = [score for score, flag in zip(scores, paused) if flag and not math.isnan(score)]
    min_scores = [score for score, flag in zip(scores, min_amount) if flag and not math.isnan(score)]
    normal_scores = [score for score, flag in zip(scores, normal) if flag and not math.isnan(score)]
    return {
        "rows": len(rows),
        "paused_count": sum(paused),
        "paused_ratio": sum(paused) / len(rows) if rows else math.nan,
        "min_count": sum(min_amount),
        "min_ratio": sum(min_amount) / len(rows) if rows else math.nan,
        "normal_count": sum(normal),
        "normal_ratio": sum(normal) / len(rows) if rows else math.nan,
        "streak_count": len(streaks),
        "streak_max": max(streaks) if streaks else 0,
        "streak_median": statistics.median(streaks) if streaks else 0,
        "paused_score_avg": statistics.mean(paused_scores) if paused_scores else math.nan,
        "min_score_avg": statistics.mean(min_scores) if min_scores else math.nan,
        "normal_score_avg": statistics.mean(normal_scores) if normal_scores else math.nan,
        "latest_state": states[-1] if states else "",
        "latest_pause_amount": amounts[-1] if amounts else math.nan,
        "latest_score": scores[-1] if scores else math.nan,
    }


def row_by_strategy(rows: list[dict[str, str]], strategy: str) -> dict[str, str]:
    for row in rows:
        if row.get("策略") == strategy:
            return row
    return {}


def latest_row(rows: list[dict[str, str]]) -> dict[str, str]:
    return rows[-1] if rows else {}


def diagnostics_for_fund(fund: dict[str, str]) -> dict[str, object]:
    prefix = f"{fund['prefix']}_{fund['code']}"
    suggestion_rows = read_rows(RESULTS_DIR / f"{prefix}_daily_suggestion.csv")
    summary_rows = read_rows(RESULTS_DIR / f"{prefix}_summary.csv")
    latest = latest_row(read_rows(RESULTS_DIR / f"{prefix}_today_buy_amount.csv"))
    holdout_rows = read_rows(RESULTS_DIR / f"{prefix}_holdout_comparison.csv")

    stats = state_stats(suggestion_rows)
    dynamic_summary = row_by_strategy(summary_rows, "QDII保守动态10-20")
    pause_summary = row_by_strategy(summary_rows, "QDII低分暂停动态")
    holdout_base = next((row for row in holdout_rows if row.get("config_label") == "未寻优基线"), {})
    holdout_opt = next((row for row in holdout_rows if row.get("config_label") == "验证集最优"), {})

    dynamic_xirr = parse_float(dynamic_summary.get("XIRR"))
    pause_xirr = parse_float(pause_summary.get("XIRR"))
    dynamic_return = parse_float(dynamic_summary.get("总收益率"))
    pause_return = parse_float(pause_summary.get("总收益率"))
    dynamic_budget = parse_float(dynamic_summary.get("资金利用率"))
    pause_budget = parse_float(pause_summary.get("资金利用率"))
    dynamic_dd = parse_float(dynamic_summary.get("最大回撤"))
    pause_dd = parse_float(pause_summary.get("最大回撤"))

    return {
        "fund_code": fund["code"],
        "fund_name": fund["name"],
        "pause_threshold": parse_float(latest.get("pause_threshold")),
        "pause_confirm_days": parse_float(latest.get("pause_confirm_days")),
        "resume_threshold": parse_float(latest.get("pause_threshold")) + 5.0,
        "normal_threshold": parse_float(latest.get("pause_threshold")) + 10.0,
        **stats,
        "dynamic_xirr": dynamic_xirr,
        "pause_xirr": pause_xirr,
        "xirr_diff": pause_xirr - dynamic_xirr,
        "dynamic_return": dynamic_return,
        "pause_return": pause_return,
        "return_diff": pause_return - dynamic_return,
        "dynamic_budget": dynamic_budget,
        "pause_budget": pause_budget,
        "budget_diff": pause_budget - dynamic_budget,
        "dynamic_dd": dynamic_dd,
        "pause_dd": pause_dd,
        "dd_diff": pause_dd - dynamic_dd,
        "holdout_base_xirr": parse_float(holdout_base.get("holdout_xirr")),
        "holdout_opt_xirr": parse_float(holdout_opt.get("holdout_xirr")),
        "holdout_base_return": parse_float(holdout_base.get("holdout_total_return")),
        "holdout_opt_return": parse_float(holdout_opt.get("holdout_total_return")),
        "holdout_base_budget": parse_float(holdout_base.get("holdout_budget_use")),
        "holdout_opt_budget": parse_float(holdout_opt.get("holdout_budget_use")),
    }


def verdict(row: dict[str, object]) -> str:
    paused_ratio = float(row["paused_ratio"])
    streak_max = int(row["streak_max"])
    xirr_diff = float(row["xirr_diff"])
    return_diff = float(row["return_diff"])
    budget_diff = float(row["budget_diff"])
    if paused_ratio > 0.35 and return_diff < -0.05:
        return "偏严，容易少买并错过上涨"
    if paused_ratio < 0.05:
        return "偏松，几乎没有暂停保护"
    if streak_max > 80 and return_diff < 0:
        return "偏严，最长暂停过久"
    if xirr_diff > 0 and budget_diff < 0:
        return "可用，但偏防守"
    return "基本合理"


def main() -> None:
    rows = [diagnostics_for_fund(fund) for fund in FUNDS]

    print("\n暂停策略配置诊断：")
    for row in rows:
        print(f"\n{row['fund_name']}（{row['fund_code']}）")
        print(
            f"参数：暂停阈值 {num(float(row['pause_threshold']))}，"
            f"确认 {num(float(row['pause_confirm_days']))} 天，"
            f"恢复最低额 {num(float(row['resume_threshold']))}，"
            f"恢复正常 {num(float(row['normal_threshold']))}"
        )
        print(
            f"历史状态：暂停 {row['paused_count']}/{row['rows']}={pct(float(row['paused_ratio']))}，"
            f"最低额 {pct(float(row['min_ratio']))}，正常动态 {pct(float(row['normal_ratio']))}；"
            f"暂停段数 {row['streak_count']}，最长 {row['streak_max']} 天，中位 {num(float(row['streak_median']))} 天"
        )
        print(
            f"策略对比：暂停策略 XIRR {pct(float(row['pause_xirr']))} vs 动态 {pct(float(row['dynamic_xirr']))}，"
            f"总收益差 {pct(float(row['return_diff']))}，资金利用率差 {pct(float(row['budget_diff']))}，"
            f"最大回撤差 {pct(float(row['dd_diff']))}"
        )
        print(
            f"holdout：未寻优 XIRR {pct(float(row['holdout_base_xirr']))}，"
            f"验证集最优 XIRR {pct(float(row['holdout_opt_xirr']))}；"
            f"未寻优总收益 {pct(float(row['holdout_base_return']))}，"
            f"验证集最优总收益 {pct(float(row['holdout_opt_return']))}"
        )
        print(f"结论：{verdict(row)}")

    output_path = RESULTS_DIR / "pause_strategy_diagnostics.csv"
    with output_path.open("w", encoding="utf-8-sig", newline="") as fh:
        fieldnames = list(rows[0].keys()) + ["verdict"]
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            out = dict(row)
            out["verdict"] = verdict(row)
            writer.writerow(out)
    print(f"\n诊断结果已保存到：{output_path}")


if __name__ == "__main__":
    main()
