"""Incremental, buy-only allocation for the v1.1.0 four-fund mix."""

from __future__ import annotations

import argparse
import json
import math
from typing import Mapping

# v1.1.0 default target weights. Keep the total exactly at 1.0.
DEFAULT_TARGETS: dict[str, float] = {
    "460300": 0.30,
    "160119": 0.30,
    "020602": 0.20,
    "006961": 0.20,
}


def calc_incremental_buys(
    current_values: Mapping[str, float],
    new_cash: float,
    targets: Mapping[str, float] = DEFAULT_TARGETS,
) -> dict[str, float]:
    """Allocate new cash toward positive target gaps without selling."""

    target_values = {str(code): float(weight) for code, weight in targets.items()}
    if not target_values or any(
        not math.isfinite(weight) or weight < 0 for weight in target_values.values()
    ):
        raise ValueError("目标权必须是非负有限数")
    if abs(sum(target_values.values()) - 1.0) > 1e-6:
        raise ValueError("目标权重总和必须等于 1.0")

    missing = sorted(set(target_values) - set(current_values))
    if missing:
        raise ValueError(f"缺少当前市值: {missing}")
    checked_values = {code: float(current_values[code]) for code in target_values}
    if any(not math.isfinite(value) or value < 0 for value in checked_values.values()):
        raise ValueError("当前市值必须是非负有限数")

    cash = float(new_cash)
    if not math.isfinite(cash) or cash < 0:
        raise ValueError("新增资金必须是非负有限数")
    cash = round(cash, 2)

    total_after = sum(checked_values.values()) + cash
    gaps = {
        code: max(0.0, total_after * weight - checked_values[code])
        for code, weight in target_values.items()
    }
    total_gap = sum(gaps.values())
    if cash == 0 or total_gap == 0:
        return {code: 0.0 for code in target_values}

    buys = {code: round(cash * (gap / total_gap), 2) for code, gap in gaps.items()}
    cents_difference = round(cash - sum(buys.values()), 2)
    if cents_difference:
        largest = max(buys, key=lambda code: (buys[code], gaps[code]))
        buys[largest] = round(buys[largest] + cents_difference, 2)
    if any(amount < 0 for amount in buys.values()):
        raise ValueError("增量分配产生了负买入金额")
    if round(sum(buys.values()), 2) != cash:
        raise ValueError("增量分配未保持新增资金守恒")
    return buys


def _parse_json_object(text: str, label: str) -> dict[str, float]:
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{label} 不是有效 JSON") from exc
    if not isinstance(value, dict):
        raise ValueError(f"{label} 必须是 JSON 对象")
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--current-values",
        required=True,
        help='JSON 对象，例如 {"460300": 3000, "160119": 3000, ...}',
    )
    parser.add_argument("--new-cash", required=True, type=float)
    parser.add_argument(
        "--targets",
        help="可选 JSON 目标权重对象；默认使用 v1.1.0 四资产权重",
    )
    args = parser.parse_args()
    current_values = _parse_json_object(args.current_values, "current-values")
    targets = (
        _parse_json_object(args.targets, "targets") if args.targets else DEFAULT_TARGETS
    )
    buys = calc_incremental_buys(current_values, args.new_cash, targets)
    print(
        json.dumps(
            {
                "new_cash": round(args.new_cash, 2),
                "buys": buys,
                "buy_total": round(sum(buys.values()), 2),
                "sell_required": False,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
