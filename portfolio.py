#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
组合每日汇总：读取各基金最新建议，输出组合级别的买入建议和暂停历史。

用法：
python portfolio.py
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

from core.config import FUNDS, RESULTS_DIR
from core.utils import parse_float, amount_text, read_last_row, read_rows


try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def pause_history(path: Path) -> tuple[int, list[dict[str, str]]]:
    rows = read_rows(path)
    paused_rows = []
    for row in rows:
        state = str(row.get("暂停状态", "")).strip()
        pause_amount = parse_float(row.get("建议金额_低分暂停动态"), default=math.nan)
        model_amount = parse_float(row.get("模型建议金额_低分暂停动态"), default=math.nan)
        if state == "暂停" or pause_amount == 0.0 or model_amount == 0.0:
            paused_rows.append(row)
    return len(paused_rows), paused_rows[-5:]


def main() -> None:
    RESULTS_DIR.mkdir(exist_ok=True)
    output_rows: list[dict[str, object]] = []
    detail_rows: list[tuple[dict[str, object], dict[str, str]]] = []
    total_amount = 0.0

    print("\n组合今日调度建议：")
    for fund in FUNDS:
        row = read_last_row(RESULTS_DIR / str(fund["latest_file"]))
        detail_path = RESULTS_DIR / str(fund["detail_file"])
        detail_row = read_last_row(detail_path) if detail_path.exists() else row

        primary_buy = parse_float(
            row.get("buy_amount", detail_row.get("primary_buy_amount", detail_row.get("recommended_amount"))),
            default=0.0,
        )
        primary_model = parse_float(row.get("model_amount", detail_row.get("primary_model_amount")), default=math.nan)
        interface_limit = parse_float(detail_row.get("interface_purchase_limit", row.get("limit")), default=math.nan)
        effective_limit = parse_float(row.get("limit", detail_row.get("effective_purchase_limit")), default=math.nan)
        pause_state = str(row.get("pause_state", detail_row.get("pause_state", ""))).strip()
        row_reason = str(row.get("reason", "")).strip()
        pause_reason = str(row.get("pause_reason", detail_row.get("pause_reason", ""))).strip()
        anti_smile_reason = str(row.get("anti_smile_reason", detail_row.get("anti_smile_guard_reason", ""))).strip()
        strategy = str(row.get("strategy", detail_row.get("primary_strategy_name", detail_row.get("recommended_strategy", "")))).strip()
        execution_reason = str(detail_row.get("execution_reason", row_reason)).strip()

        action = str(row.get("action", "")).strip() or ("暂停/不买" if primary_buy <= 0 else f"买入 {amount_text(primary_buy)} 元")
        total_amount += max(primary_buy, 0.0)
        print(
            f"{fund['priority']}. {fund['name']}（{fund['code']}）：{action}；"
            f"主策略 {strategy}；模型值 {amount_text(primary_model)}；"
            f"暂停状态 {pause_state or '无'}；接口限额 {amount_text(interface_limit)}；"
            f"实操限额 {amount_text(effective_limit)}；"
            f"{pause_reason or anti_smile_reason or execution_reason or '按建议执行'}"
        )

        output_rows.append({
            "priority": fund["priority"],
            "fund_code": fund["code"],
            "fund_name": fund["name"],
            "date": row.get("date", ""),
            "action": action,
            "buy_amount": amount_text(primary_buy),
            "strategy": strategy,
            "pause_state": pause_state,
            "reason": row_reason or pause_reason or anti_smile_reason or execution_reason,
            "limit": amount_text(effective_limit),
        })
        detail_rows.append((fund, detail_row))

    print(f"组合合计：{amount_text(total_amount)} 元/日")

    print("\n暂停策略历史验证：")
    for fund in FUNDS:
        count, latest_paused = pause_history(RESULTS_DIR / str(fund["history_file"]))
        print(f"{fund['name']}（{fund['code']}）：历史暂停/0元记录 {count} 条")
        if latest_paused:
            examples = []
            for r in latest_paused:
                amt = parse_float(r.get("建议金额_低分暂停动态"), default=math.nan)
                examples.append(f"{r.get('date', '')}={amount_text(amt)}元/{r.get('暂停状态', '')}")
            print("  最近样例：" + "；".join(examples))

    import csv
    output_path = RESULTS_DIR / "portfolio_today_recommendation.csv"
    if output_rows:
        with output_path.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(output_rows[0].keys()))
            writer.writeheader()
            writer.writerows(output_rows)
    print(f"\n组合汇总已保存到：{output_path}")

    detail_path = RESULTS_DIR / "portfolio_today_recommendation_detail.csv"
    with detail_path.open("w", encoding="utf-8-sig", newline="") as fh:
        fieldnames = [
            "priority", "fund_code", "fund_name", "role", "date", "action",
            "primary_strategy", "primary_model_amount", "primary_buy_amount",
            "dynamic_buy_amount", "pause_buy_amount", "pause_state", "pause_reason",
            "anti_smile_guard_active", "anti_smile_guard_reason",
            "interface_purchase_limit", "effective_purchase_limit",
            "purchase_limit_source", "execution_reason",
        ]
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for fund, drow in detail_rows:
            pb = parse_float(drow.get("primary_buy_amount", drow.get("recommended_amount")), default=0.0)
            writer.writerow({
                "priority": fund["priority"],
                "fund_code": fund["code"],
                "fund_name": fund["name"],
                "role": fund["role"],
                "date": drow.get("date", ""),
                "action": "暂停/不买" if pb <= 0 else f"买入 {amount_text(pb)} 元",
                "primary_strategy": str(drow.get("primary_strategy_name", drow.get("recommended_strategy", ""))).strip(),
                "primary_model_amount": amount_text(parse_float(drow.get("primary_model_amount"), default=math.nan)),
                "primary_buy_amount": amount_text(pb),
                "dynamic_buy_amount": amount_text(parse_float(drow.get("dynamic_buy_amount"), default=math.nan)),
                "pause_buy_amount": amount_text(parse_float(drow.get("pause_buy_amount"), default=math.nan)),
                "pause_state": str(drow.get("pause_state", "")).strip(),
                "pause_reason": str(drow.get("pause_reason", "")).strip(),
                "anti_smile_guard_active": str(drow.get("anti_smile_guard_active", "")).strip(),
                "anti_smile_guard_reason": str(drow.get("anti_smile_guard_reason", "")).strip(),
                "interface_purchase_limit": amount_text(parse_float(drow.get("interface_purchase_limit"), default=math.nan)),
                "effective_purchase_limit": amount_text(parse_float(drow.get("effective_purchase_limit"), default=math.nan)),
                "purchase_limit_source": drow.get("purchase_limit_source", ""),
                "execution_reason": str(drow.get("execution_reason", "")).strip(),
            })
    print(f"详细组合汇总已保存到：{detail_path}")


if __name__ == "__main__":
    main()
