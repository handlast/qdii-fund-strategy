#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
组合每日汇总：读取各基金最新建议，输出组合级别的买入建议和暂停历史。

用法：
python portfolio.py
"""

from __future__ import annotations

import csv
import math
import sys
from collections.abc import Mapping
from datetime import date as dt_date
from pathlib import Path

from core.config import FUNDS, RESULTS_DIR
from core.utils import parse_float, amount_text, read_last_row, read_rows
from strategies.personal_daily_contract import ALLOWED_FUND_CODES


CONTRACT_FUND_CODES = ALLOWED_FUND_CODES
_CONTRACT_FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "date": ("date", "日期"),
    "fund_code": ("fund_code", "基金代码"),
    "fund_name": ("fund_name", "基金名称"),
    "recommendation_amount": ("recommendation_amount", "建议买入金额_元"),
    "allowed_manual_execution": ("allowed_manual_execution", "允许人工执行"),
    "eligible": ("eligible",),
    "code_ready": ("code_ready",),
    "contract_ready": ("contract_ready",),
    "nonzero_daily_amount_allowed": ("nonzero_daily_amount_allowed",),
    "data_status": ("data_status", "数据状态"),
}
_REQUIRED_CONTRACT_FIELDS = tuple(_CONTRACT_FIELD_ALIASES)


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


def _contract_field(row: Mapping[str, object], field_name: str) -> tuple[bool, object]:
    for name in _CONTRACT_FIELD_ALIASES[field_name]:
        if name in row:
            return True, row[name]
    return False, None


def _contract_bool(value: object) -> bool | None:
    if type(value) is bool:
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized == "true":
            return True
        if normalized == "false":
            return False
    return None


def _contract_amount(value: object) -> float | None:
    try:
        amount = float(str(value).strip().replace(",", ""))
    except (AttributeError, TypeError, ValueError):
        return None
    return amount if math.isfinite(amount) else None


def evaluate_contract_recommendation_row(
    row: Mapping[str, object] | None,
    *,
    expected_code: str | None = None,
) -> dict[str, object]:
    """Validate the downstream contract projection without legacy fallbacks."""

    mapping = row if isinstance(row, Mapping) else {}
    display_code = str(expected_code or "").strip()
    values: dict[str, object] = {}
    missing: list[str] = []
    for field_name in _REQUIRED_CONTRACT_FIELDS:
        present, value = _contract_field(mapping, field_name)
        if not present:
            missing.append(field_name)
        else:
            values[field_name] = value

    code = str(values.get("fund_code", display_code) or display_code).strip()
    name = str(values.get("fund_name", "") or "").strip()
    date_text = str(values.get("date", "") or "").strip()
    base = {
        "fund_code": code or display_code,
        "fund_name": name,
        "date": date_text,
        "amount": 0.0,
        "action": "unavailable",
        "available": False,
        "actionable": False,
        "valid": False,
        "reason": "合同 recommendation row 不可用",
        "blocking_reasons": [],
    }

    if missing:
        reason = "合同 recommendation row 字段不完整：" + ",".join(missing)
        base["reason"] = reason
        base["blocking_reasons"] = [reason]
        return base

    if code not in CONTRACT_FUND_CODES:
        reason = f"基金代码不在合同固定范围：{code or '缺失'}"
        base["reason"] = reason
        base["blocking_reasons"] = [reason]
        return base
    if display_code and code != display_code:
        reason = f"合同基金代码与目标不一致：{code} != {display_code}"
        base["reason"] = reason
        base["blocking_reasons"] = [reason]
        return base
    if not name:
        reason = "合同基金名称缺失"
        base["reason"] = reason
        base["blocking_reasons"] = [reason]
        return base
    try:
        dt_date.fromisoformat(date_text)
    except ValueError:
        reason = "合同日期缺失或无效"
        base["reason"] = reason
        base["blocking_reasons"] = [reason]
        return base

    gate_values = {
        field_name: _contract_bool(values[field_name])
        for field_name in ("eligible", "code_ready", "nonzero_daily_amount_allowed")
    }
    if any(value is None for value in gate_values.values()):
        reason = "合同门禁字段缺失或无效"
        base["reason"] = reason
        base["blocking_reasons"] = [reason]
        return base

    if type(values["contract_ready"]) is not bool or values["contract_ready"] is not True:
        reason = "合同状态未就绪"
        base["reason"] = reason
        base["blocking_reasons"] = [reason]
        return base

    manual_execution = str(values["allowed_manual_execution"] or "").strip()
    status = str(values["data_status"] or "").strip().lower()
    amount = _contract_amount(values["recommendation_amount"])
    if amount is None:
        reason = "合同建议金额非有限或无效"
        base["reason"] = reason
        base["blocking_reasons"] = [reason]
        return base
    if amount < 0:
        reason = "合同建议金额为负数"
        base["reason"] = reason
        base["blocking_reasons"] = [reason]
        return base
    if status not in {"complete", "blocked", "diagnostic_only"}:
        reason = "合同数据状态缺失或无效"
        base["reason"] = reason
        base["blocking_reasons"] = [reason]
        return base
    if (
        gate_values["eligible"] is not True
        or gate_values["code_ready"] is not True
        or gate_values["nonzero_daily_amount_allowed"] is not True
        or manual_execution != "是"
        or status != "complete"
    ):
        reason = "合同门禁阻断或不允许人工执行"
        base["reason"] = reason
        base["blocking_reasons"] = [reason]
        return base

    base.update(
        {
            "amount": amount,
            "action": "non-actionable" if amount == 0 else "buy",
            "available": True,
            "actionable": amount > 0,
            "valid": True,
            "reason": "合同建议金额为0" if amount == 0 else "合同 recommendation row 可执行",
            "blocking_reasons": [],
        }
    )
    return base


def find_contract_recommendation_file(
    fund: Mapping[str, object],
    results_dir: Path,
) -> Path | None:
    """Return only an explicit or contract-named recommendation source."""

    configured = str(fund.get("contract_file") or "").strip()
    if configured:
        path = results_dir / configured
        if path.name.lower().endswith("_latest_recommendation.csv"):
            return None
        return path if path.is_file() else None

    code = str(fund.get("code") or "").strip()
    if not code or not results_dir.exists():
        return None
    legacy_paths = {
        results_dir / configured
        for key in ("detail_file", "latest_file")
        if (configured := str(fund.get(key) or "").strip())
    }
    try:
        candidates = [
            path
            for path in results_dir.glob(f"*_{code}_contract_recommendation.csv")
            if path.is_file() and path not in legacy_paths
        ]
    except OSError:
        return None
    if not candidates:
        return None

    def sort_key(path: Path) -> tuple[float, str]:
        try:
            return (path.stat().st_mtime, path.name)
        except OSError:
            return (0.0, path.name)

    return max(candidates, key=sort_key)


def _read_contract_row(path: Path | None) -> dict[str, str]:
    if path is None or not path.exists():
        return {}
    try:
        return read_last_row(path)
    except (OSError, UnicodeError, ValueError, csv.Error):
        return {}


def main() -> None:
    RESULTS_DIR.mkdir(exist_ok=True)
    output_rows: list[dict[str, object]] = []
    detail_rows: list[tuple[dict[str, object], dict[str, object]]] = []
    total_amount = 0.0

    print("\n组合今日调度建议：")
    for fund in FUNDS:
        code = str(fund.get("code") or "").strip()
        contract_path = find_contract_recommendation_file(fund, RESULTS_DIR)
        contract_row = _read_contract_row(contract_path)
        contract = evaluate_contract_recommendation_row(contract_row, expected_code=code)
        primary_buy = float(contract["amount"])
        primary_model = math.nan
        interface_limit = math.nan
        effective_limit = math.nan
        pause_state = ""
        row_reason = str(contract["reason"])
        pause_reason = ""
        anti_smile_reason = ""
        strategy = ""
        execution_reason = row_reason

        action = str(contract["action"])
        if bool(contract["actionable"]):
            total_amount += primary_buy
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
            "date": contract["date"],
            "action": action,
            "buy_amount": amount_text(primary_buy),
            "strategy": strategy,
            "pause_state": pause_state,
            "reason": row_reason or pause_reason or anti_smile_reason or execution_reason,
            "limit": amount_text(effective_limit),
        })
        detail_rows.append((fund, contract))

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
            pb = float(drow["amount"])
            writer.writerow({
                "priority": fund["priority"],
                "fund_code": fund["code"],
                "fund_name": fund["name"],
                "role": fund["role"],
                "date": drow["date"],
                "action": drow["action"],
                "primary_strategy": "",
                "primary_model_amount": "",
                "primary_buy_amount": amount_text(pb),
                "dynamic_buy_amount": "",
                "pause_buy_amount": "",
                "pause_state": "",
                "pause_reason": "",
                "anti_smile_guard_active": "",
                "anti_smile_guard_reason": "",
                "interface_purchase_limit": "",
                "effective_purchase_limit": "",
                "purchase_limit_source": "",
                "execution_reason": drow["reason"],
            })
    print(f"详细组合汇总已保存到：{detail_path}")


if __name__ == "__main__":
    main()
