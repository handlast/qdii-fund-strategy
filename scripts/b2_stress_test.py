"""Offline B2 stress study. Run python -m scripts.b2_stress_test."""

from pathlib import Path
import hashlib
import json

import numpy as np
import pandas as pd

from scripts.backtest_b2_broad_v1_1 import DATA, CODES, INITIAL, replay

W = np.array([0.2, 0.2, 0.2, 0.4])
FEE = 0.0005
OUT = Path(__file__).resolve().parents[1] / "reports/v2_stress_test"


def simulate(returns, start, executions):
    n, days, _ = returns.shape
    price = np.broadcast_to(start, (n, 4)).copy()
    held = np.zeros_like(price)
    cash = np.full(n, INITIAL)
    value = cash.copy()
    peak = value.copy()
    mdd = np.zeros(n)
    last_high = np.zeros(n, int)
    longest = last_high.copy()
    for day in range(days + 1):
        prev = price
        if day:
            price = prev * (1 + returns[:, day - 1])
        if executions[day]:
            target = np.floor(value[:, None] * W / prev / 100) * 100
            delta = target - held
            buys = delta.clip(min=0)
            sells = (-delta).clip(min=0)
            cash += (sells * price).sum(axis=1) * (1 - FEE)
            while True:
                short = (buys * price).sum(axis=1) * (1 + FEE) > cash + 1e-9
                if not short.any():
                    break
                buys[short, (buys[short] * price[short]).argmax(axis=1)] -= 100
            cash -= (buys * price).sum(axis=1) * (1 + FEE)
            held += buys - sells
            assert cash.min() >= -1e-8 and held.min() >= 0
        value = cash + (held * price).sum(axis=1)
        peak = np.maximum(peak, value)
        mdd = np.minimum(mdd, value / peak - 1)
        underwater = value < peak
        longest = np.maximum(longest, np.where(underwater, day - last_high, 0))
        last_high = np.where(underwater, last_high, day)
    return np.column_stack(
        [value / INITIAL - 1, (value / INITIAL) ** (252 / days) - 1, mdd, longest]
    )


def experiment(sample, prices, n, days, kind):
    rng = np.random.default_rng(42)
    mean = sample.mean(axis=0)
    corr = np.corrcoef(sample.T)
    vol = sample.std(axis=0, ddof=1)
    if kind in ("A", "B"):
        mean[-1] = np.expm1(np.log1p(0 if kind == "A" else -0.03) / 252)
        corr[-1, :3] = corr[:3, -1] = -0.25 if kind == "A" else 0.35
        if kind == "A":
            vol[-1] *= 2
    chol = np.linalg.cholesky(corr)
    exe = np.zeros(days + 1, bool)
    exe[0] = True
    exe[64::63] = True
    results = []
    for i in range(0, n, 100):
        count = min(100, n - i)
        if kind in ("bootstrap", "C", "block_control"):
            starts = rng.integers(0, len(sample) - 19, size=(count, (days + 19) // 20))
            idx = (starts[:, :, None] + np.arange(20)).reshape(count, -1)[:, :days]
            returns = sample[idx]
            if kind == "C":
                historical = np.expm1(np.log1p(sample[:, 2]).mean() * 252)
                factor = ((1 + historical - 0.06) / (1 + historical)) ** (1 / 252)
                returns[:, :, 2] = (1 + returns[:, :, 2]) * factor - 1
        else:
            returns = (rng.standard_normal((count, days, 4)) @ chol.T) * vol + mean
        assert np.isfinite(returns).all() and returns.min() > -1
        results.append(simulate(returns, prices, exe))
    return np.vstack(results)


def main():
    p = pd.read_csv(DATA, index_col=0, parse_dates=True)[CODES]
    assert (
        len(p) == 1905
        and p.index.is_unique
        and p.index.is_monotonic_increasing
        and (p > 0).all().all()
    )
    r = p.pct_change().iloc[1:].to_numpy()
    first = p.iloc[0].to_numpy()
    q = p.index.to_period("Q")
    check = simulate(r[None], first, np.r_[True, q[1:] != q[:-1]])[0]
    ledger = replay(p, W, rule="quarterly")
    expected = ledger.assets.iloc[-1] / INITIAL - 1
    assert abs(check[0] - expected) < 1e-12
    curve = np.r_[INITIAL, ledger.assets]
    assert abs(check[2] - np.min(curve / np.maximum.accumulate(curve) - 1)) < 1e-12
    frames = []
    losses = {}
    for name, n, years in [
        ("bootstrap", 5000, 5),
        ("normal_control", 2000, 3),
        ("A", 2000, 3),
        ("B", 2000, 3),
        ("block_control", 2000, 3),
        ("C", 2000, 3),
    ]:
        values = experiment(r, first, n, years * 252, name)
        percentiles = [5, 10, 25, 50, 75, 95]
        frame = pd.DataFrame(
            np.percentile(values, percentiles, axis=0),
            columns=["total", "annual", "mdd", "underwater_days"],
        )
        frame.insert(0, "percentile", percentiles)
        frame.insert(0, "scenario", name)
        frames.append(frame)
        losses[name] = int((values[:, 0] < 0).sum())
    table = pd.concat(frames)
    notes = "本金10万元，使用样本首日后复权价，首日建仓后模拟完整收益期；按每63个交易日季末冻结数量，下一日收盘执行，100份整手，单边万五。水下期统计连续低于历史峰值的收盘日，含期末未修复期，回到峰值即结束。分位数为各指标边际分位。A/B 使用简单日收益多元正态及历史股票均值、波动、相关；债券均值按期望财富一年复合增长率校准。C以20日联合区块保留分布，并按历史几何年化收益降低6个百分点平移红利对数收益。配对对照使用相同随机数与未冲击的历史参数。"
    OUT.mkdir(parents=True, exist_ok=True)
    data = dict(
        seed=42,
        source_sha256=hashlib.sha256(DATA.read_bytes()).hexdigest(),
        numpy=np.__version__,
        notes=notes,
        loss_counts=losses,
        quantiles=table.to_dict("records"),
    )
    (OUT / "summary.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf8"
    )
    text = (
        notes
        + "\n\n"
        + table.to_markdown(index=False, floatfmt=".6f")
        + "\n\n期末亏损条数 "
        + str(losses)
    )
    (OUT / "summary.md").write_text(
        "# B2 季度组合压力测试\n\n" + text + "\n", encoding="utf8"
    )
    print(
        table[(table.scenario == "bootstrap") | table.percentile.isin([5, 50, 95])]
        .round(5)
        .to_string(index=False),
        losses,
    )


if __name__ == "__main__":
    main()
