"""v1.1.0 四基金季度增量调仓计算器。"""

from __future__ import annotations

import argparse
import json

from scripts.mechanical_allocation import calc_incremental_buys as allocate

DEFAULT_TARGETS = {"460300": 0.10, "160119": 0.10, "020602": 0.10, "006961": 0.70}


def calc_incremental_buys(
    current_values: dict[str, float],
    new_cash: float,
    targets: dict[str, float] = DEFAULT_TARGETS,
) -> dict[str, float]:
    if current_values.keys() != targets.keys():
        raise ValueError("当前市值与目标权重必须包含相同的基金代码")
    return allocate(current_values, new_cash, targets)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cash", type=float, help="本季新增资金（元）")
    parser.add_argument("--targets", help="四只基金的 JSON 目标权重，默认 30/70")
    for code in DEFAULT_TARGETS:
        parser.add_argument(f"--v{code}", type=float, help=f"{code} 当前市值（元）")
    args = parser.parse_args()

    try:
        targets = DEFAULT_TARGETS if args.targets is None else json.loads(args.targets)
        if not isinstance(targets, dict) or targets.keys() != DEFAULT_TARGETS.keys():
            raise ValueError("目标权重必须是包含全部四只基金代码的 JSON 对象")
        current_values = {}
        for code in DEFAULT_TARGETS:
            value = getattr(args, f"v{code}")
            current_values[code] = (
                value
                if value is not None
                else float(input(f"请输入 {code} 当前市值（元）："))
            )
        cash = (
            args.cash if args.cash is not None else float(input("本季新增资金（元）："))
        )
        buys = calc_incremental_buys(current_values, cash, targets)
    except (ValueError, TypeError, EOFError) as error:
        parser.error(str(error))

    total_after = sum(current_values.values()) + sum(buys.values())
    print("基金代码  目标权重  当前市值  建议买入  买后市值  买后权重  偏离")
    for code in DEFAULT_TARGETS:
        target = float(targets[code])
        current = current_values[code]
        buy = buys[code]
        after = current + buy
        weight = after / total_after if total_after else 0.0
        print(
            f"{code}  {target:8.2%}  {current:8.2f}  {buy:8.2f}  "
            f"{after:8.2f}  {weight:8.2%}  {weight - target:+.2%}"
        )
    print(f"合计投入 {sum(buys.values()):.2f} 元，买后总市值 {total_after:.2f} 元")


if __name__ == "__main__":
    main()
