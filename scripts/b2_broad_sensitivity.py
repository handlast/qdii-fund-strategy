"""Independent weight-drift audit and offline sensitivity tables."""

import numpy as np
import pandas as pd

from scripts.backtest_b2_broad_v1_1 import DATA, OUT, replay, metrics


def drift_nav(prices):
    w = np.array([0.2, 0.2, 0.2, 0.4])
    p = prices.to_numpy()
    month = prices.index.to_period("M")
    starts = np.r_[0, np.flatnonzero(month[1:] != month[:-1]) + 1]
    end = np.r_[starts[1:] - 1, len(p) - 1]
    within = p[end] / p[starts]
    gap = p[starts[1:]] / p[end[:-1]]
    post = np.tile(w, (len(starts), 1))
    # Simultaneous vector updates propagate the predecessor boundary condition.
    # Each pass fixes at least one more month exactly, without a daily event loop.
    for _ in starts[1:]:
        capital = 1 + (post[:-1] * (within[:-1] - 1)).sum(axis=1, keepdims=True)
        signal = post[:-1] * within[:-1] / capital
        before = signal * gap
        gross = 1 + (signal * (gap - 1)).sum(axis=1, keepdims=True)
        desired = w * gap
        retained = np.minimum(before, desired)
        buys = desired - retained
        needed = buys.sum(axis=1, keepdims=True)
        factor = np.minimum(
            1, (gross - retained.sum(axis=1, keepdims=True)) / np.maximum(needed, 1e-30)
        )
        post[1:] = (retained + buys * factor) / gross
    boundary = 1 + (post[:-1] * (p[starts[1:]] / p[starts[:-1]] - 1)).sum(axis=1)
    group = np.searchsorted(starts, np.arange(len(p)), side="right") - 1
    return np.r_[1, boundary.cumprod()][group] * (
        1 + (post[group] * (p / p[starts[group]] - 1)).sum(axis=1)
    )


def main():
    prices = pd.read_csv(DATA, index_col=0, parse_dates=True)
    weights = [0.2, 0.2, 0.2, 0.4]
    error = max(abs(drift_nav(prices) - replay(prices, weights, 0, 0).assets / 100000))
    assert error < 1e-10
    capital, rules, costs = [], [], []
    for initial in [50000, 100000, 200000, 500000]:
        frame = replay(prices, weights, initial=initial)
        m = metrics(frame, initial)
        fractional = metrics(replay(prices, weights, lot=0, initial=initial), initial)
        exposures = (
            frame.filter(like="shares_").to_numpy()
            * prices.to_numpy()
            / frame.assets.to_numpy()[:, None]
        )
        capital.append(
            [
                initial,
                m["cash"] * 100,
                (fractional["annual"] - m["annual"]) * 100,
                abs(exposures[:, :3].sum(axis=1) - 0.6).mean() * 100,
                abs(exposures[:, 3] - 0.4).mean() * 100,
            ]
        )
    for rule in ["monthly", "quarterly", "threshold"]:
        frame = replay(prices, weights, rule=rule)
        m = metrics(frame, 100000)
        rules.append(
            [
                rule,
                m["total"] * 100,
                m["mdd"] * 100,
                m["turnover"] * 100,
                frame.fee.sum(),
            ]
        )
    for cost in [0.0005, 0.0015, 0.003]:
        m = metrics(replay(prices, weights, cost), 100000)
        costs.append([cost * 100, m["total"] * 100, m["annual"] * 100, m["mdd"] * 100])
    tables = [
        pd.DataFrame(
            capital,
            columns=[
                "本金",
                "现金%",
                "年化折损pp",
                "股票平均绝对偏离pp",
                "国债平均绝对偏离pp",
            ],
        ),
        pd.DataFrame(
            rules, columns=["机制", "收益%", "最大回撤%", "换手%", "手续费元"]
        ),
        pd.DataFrame(costs, columns=["成本%", "收益%", "年化%", "最大回撤%"]),
    ]
    content = (
        f"# B2 敏感性\n\n逐日最大净值误差 {error:.3g}。成本及本金实验使用后复权收盘价。历史文件仅含收盘价。偏离按总资产计，每个交易日收盘检查，下一交易日执行。年度折损基准为同本金同成本碎股组合。\n\n"
        + "\n\n".join(t.to_markdown(index=False, floatfmt=".4f") for t in tables)
    )
    OUT.mkdir(exist_ok=True, parents=True)
    (OUT / "sensitivity_matrix.md").write_text(content + "\n", encoding="utf-8")
    print(content)


if __name__ == "__main__":
    main()
