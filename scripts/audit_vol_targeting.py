"""Offline v1.1.0 volatility-targeting audit."""

import csv
import hashlib
import json
from datetime import date
from math import sqrt
from statistics import mean, quantiles, stdev

if __package__:
    from . import audit_v110_allocation_tiers as base
else:
    import audit_v110_allocation_tiers as base

START = date(2024, 3, 12)
END = date(2026, 12, 1)
STRATEGIES = ("静态 60/40", "A 连续波动目标", "B 两档滞回", "静态 30/70")


def signals(prices):
    """Each 20-return window ends on T; B's reference ends on T-1."""
    returns = []
    vols = []
    yield None, None
    for previous, current in zip(prices, prices[1:]):
        if previous is None or current is None:
            returns.clear()
            vols.clear()
            yield None, None
            continue
        returns.append(mean(b / a - 1 for a, b in zip(previous[:3], current[:3])))
        if len(returns) < 20:
            yield None, None
            continue
        vol = stdev(returns[-20:]) * sqrt(252)
        bands = None
        if len(vols) >= 120:
            percentiles = quantiles(vols[-120:], n=5, method="inclusive")
            bands = percentiles[2], percentiles[3]
        yield vol, bands
        vols.append(vol)


def state_target(current, vol, bands):
    if bands is None:
        return current
    low, high = bands
    if current == 0.6 and vol > high:
        return 0.3
    if current == 0.3 and vol < low:
        return 0.6
    return current


def weights(equity):
    return (equity / 3,) * 3 + (1 - equity,)


def replay(panel, trading, quarters, months, strategy, fee):
    prices_by_day = dict(panel)
    ordered_days = sorted(trading)
    indicators = dict(
        zip(ordered_days, signals([prices_by_day.get(d) for d in ordered_days]))
    )
    state = 0.3 if strategy == STRATEGIES[3] else 0.6
    values = [base.CAPITAL * w for w in weights(state)]
    previous = panel[0][1]
    curve, orders = [], []
    pending = None
    for day, prices in panel:
        values = [v * p / old for v, p, old in zip(values, prices, previous)]
        previous = prices
        if day in trading:
            vol, bands = indicators[day]
            order = pending
            pending = None
            if strategy in (STRATEGIES[0], STRATEGIES[3]) and day in quarters:
                order = day, state, "quarter_end"
            if order is not None:
                signal_day, target, reason = order
                gross = sum(values)
                holdings, turnover, cost = base.rebalance(values, weights(target), fee)
                buys = sum(max(0.0, a - b) for a, b in zip(holdings, values))
                sells = sum(max(0.0, b - a) for a, b in zip(holdings, values))
                values = holdings
                orders.append(
                    {
                        "signal_date": signal_day.isoformat(),
                        "execution_date": day.isoformat(),
                        "reason": reason,
                        "target_equity": target,
                        "pretrade_value": gross,
                        "posttrade_value": sum(values),
                        "buys": buys,
                        "sells": sells,
                        "turnover": turnover,
                        "fee": cost,
                    }
                )
            if strategy == STRATEGIES[1] and vol is not None:
                target = min(0.6, max(0.2, 0.6 * 0.12 / vol)) if vol else 0.6
                actual = sum(values[:3]) / sum(values)
                if day in months or abs(target - actual) > 0.10:
                    pending = day, target, "month_end" if day in months else "deadband"
            if strategy == STRATEGIES[2]:
                target = state_target(state, vol, bands)
                if target != state:
                    pending = day, target, "state_change"
                    state = target
        curve.append((day, sum(values)))
    return curve, orders, pending


def audit():
    histories, sources = zip(
        *(base.read_nav(base.RAW / f"nav_{code}.js", code) for code in base.CODES)
    )
    dates = sorted(
        d for d in set.intersection(*(set(s) for s in histories)) if START <= d <= END
    )
    if not dates or dates[0] != START or dates[-1] != END:
        raise ValueError("Frozen common NAV endpoints are missing")
    panel = [(day, tuple(s[day] for s in histories)) for day in dates]
    calendar_bytes = base.CALENDAR.read_bytes()
    calendar = [
        date.fromisoformat(row["date"])
        for row in csv.DictReader(calendar_bytes.decode("utf-8-sig").splitlines())
    ]
    # The local exchange calendar ends Nov 27; both remaining weekdays have all four NAVs.
    tail = [date(2026, 11, 30), END]
    if calendar[-1] != date(2026, 11, 27) or not set(tail).issubset(dates):
        raise ValueError("Unexpected local exchange calendar coverage")
    calendar += tail
    trading = {d for d in calendar if START <= d <= END}
    missing = trading - set(dates)
    if missing != {date(2024, 3, 13)} or set(dates) - trading != {date(2024, 6, 30)}:
        raise ValueError("Unexpected difference between the NAV and trading calendars")
    quarters = base.quarter_ends(calendar) & trading
    months = {
        day
        for day, following in zip(calendar, calendar[1:])
        if day.month != following.month
    } & trading
    years = (END - START).days / 365.25
    results = {}
    for strategy in STRATEGIES:
        runs = {}
        for name, fee in (("zero", 0.0), ("net", base.FEE)):
            curve, orders, pending = replay(
                panel, trading, quarters, months, strategy, fee
            )
            runs[name] = base.metrics(curve) | {
                "ending_value": curve[-1][1],
                "rebalance_count": sum(row["turnover"] > 1e-8 for row in orders),
                "annualized_turnover": sum(
                    row["turnover"] / row["pretrade_value"] for row in orders
                )
                / years,
                "fees_paid": sum(row["fee"] for row in orders),
                "orders": orders,
                "unfilled_at_end": [pending[0].isoformat(), *pending[1:]]
                if pending
                else None,
            }
        runs["net"]["terminal_friction_cost"] = (
            runs["zero"]["ending_value"] - runs["net"]["ending_value"]
        )
        runs["zero"]["terminal_friction_cost"] = 0.0
        results[strategy] = runs
    verdict = {
        strategy: {
            benchmark: {
                metric: results[strategy]["net"][metric]
                - results[benchmark]["net"][metric]
                for metric in ("calmar", "cagr", "max_drawdown")
            }
            for benchmark in (STRATEGIES[0], STRATEGIES[3])
        }
        for strategy in STRATEGIES[1:3]
    }
    return {
        "research_only": True,
        "start": START.isoformat(),
        "end": END.isoformat(),
        "nav_days": len(dates),
        "trading_days": len(trading) - len(missing),
        "excluded_missing_nav_dates": [d.isoformat() for d in sorted(missing)],
        "capital": base.CAPITAL,
        "risk_free_rate": 0.0,
        "one_way_fee": base.FEE,
        "fund_sources": dict(zip(base.CODES, sources)),
        "calendar_sha256": hashlib.sha256(calendar_bytes).hexdigest(),
        "results": results,
        "net_differences": verdict,
    }


def markdown(result):
    lines = [
        "# v1.1.0 波动率目标对比复核",
        "",
        f"共同区间为 **{result['start']} 至 {result['end']}**，"
        f"{result['nav_days']} 个共同估值日、{result['trading_days']} 个交易日。"
        "使用本地真实净值和分红再投入序列，无补值。"
        "2024-06-30 周日净值计入估值，对信号、滚动窗口和成交均无独立交易日贡献。"
        "2024-03-13 缺共同净值，信号窗口从 2024-03-14 的净值重新起算，"
        "3 月 12 日至 14 日的跨日变化仅计入组合估值。",
        "",
        "初始一次建仓 18,000 元，三只权益等权，剩余配置 006961。"
        "静态组沿用季末最后交易日净值成交，实验组在下一交易日净值成交。"
        "T 日冻结目标权重，T+1 先按原持仓计入当天涨跌，再按该日净值和扣费后资金达到目标权重。"
        "建仓和期末均无调仓费，费用模型只对实际调仓买卖分别收取 0.15%。",
        "",
        "波动率以三只权益每日等权收益的 20 个交易日样本标准差乘 √252 计算。"
        "A 的月末或严格超过 10 个百分点偏差触发条件使用 T 日实际持仓。"
        "B 使用 T 日之前 120 个有效波动率值计算线性插值分位数，严格高于 80% 分位降至 30%，"
        "严格低于 60% 分位恢复至 60%。两个实验组热身期间均持有初始 60/40。",
        "",
        "CAGR 按自然日年化。波动率和夏普沿用上一轮相邻共同估值日收益和 252 年化，rf 为 0%。"
        "回撤金额按 18,000 元折算。年化换手按逐次买卖成交金额之和除以调仓前组合价值，"
        "再按样本年数年化。终值损耗为各自零费终值减含费终值。",
        "",
        "| 策略 | 费用 | CAGR | 累计 | 最大回撤 | 高点 → 谷底 | 浮亏（元） | 年化波动 | "
        "夏普 | 卡玛 | 调仓 | 年化双边换手 | 总手续费（元） | 终值损耗（元） |",
        "|---|---|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for strategy, runs in result["results"].items():
        for name, row in runs.items():
            label = "零" if name == "zero" else "双边各 0.15%"
            lines.append(
                f"| {strategy} | {label} | {row['cagr']:.4%} | {row['total_return']:.4%} | "
                f"{row['max_drawdown']:.4%} | {row['drawdown_peak']} → {row['drawdown_trough']} | "
                f"{row['drawdown_on_18000']:.2f} | {row['annualized_volatility']:.4%} | "
                f"{row['sharpe']:.4f} | {row['calmar']:.4f} | {row['rebalance_count']} | "
                f"{row['annualized_turnover']:.4%} | {row['fees_paid']:.2f} | "
                f"{row['terminal_friction_cost']:.2f} |"
            )
    lines += [
        "",
        "## 含费判决",
        "",
        "以卡玛提升判定风险调整后增量，同时给出收益和回撤差。"
        "所有差值均为实验组减对照组，回撤差为正表示回撤更浅。",
        "",
        "| 实验组 | 对照组 | 卡玛差 | CAGR 差（百分点） | 最大回撤差（百分点） | 卡玛提升 |",
        "|---|---|---:|---:|---:|---|",
    ]
    for strategy, comparisons in result["net_differences"].items():
        for benchmark, delta in comparisons.items():
            verdict = "是" if delta["calmar"] > 0 else "否"
            lines.append(
                f"| {strategy} | {benchmark} | {delta['calmar']:+.4f} | "
                f"{delta['cagr'] * 100:+.4f} | {delta['max_drawdown'] * 100:+.4f} | {verdict} |"
            )
    lines += [
        "",
        "运行 `python -B -X utf8 scripts/audit_vol_targeting.py` 重建本报告和 JSON。"
        "JSON 内含原始快照哈希、完整精度指标、逐笔信号日与成交日以及买卖费用。",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    result = audit()
    output = base.ROOT / "reports/vol_targeting_audit"
    output.with_suffix(".md").write_text(
        markdown(result), encoding="utf-8", newline="\n"
    )
    output.with_suffix(".json").write_text(
        json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
