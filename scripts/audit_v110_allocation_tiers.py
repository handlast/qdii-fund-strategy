"""Offline quarterly allocation replay over four locally cached fund histories."""

import csv
import hashlib
import io
import json
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from math import isfinite, sqrt
from pathlib import Path
from statistics import mean, stdev

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "reports/b2_broad_v1_1/off_exchange_sources"
CALENDAR = ROOT / "data/research/etf_broad_hfq_2019_2026/close.csv"
CODES = ("460300", "160119", "020602", "006961")
CAPITAL = 18_000
FEE = 0.0015
TIERS = {
    "按仓库资产分类": {
        f"{stock}/{100 - stock}": (stock / 300,) * 3 + (1 - stock / 100,)
        for stock in (60, 30, 20, 0)
    },
    "按题设逐只权重": {
        "60/40": (0.30, 0.30, 0.20, 0.20),
        "30/70": (0.15, 0.15, 0.35, 0.35),
        "20/80": (0.10, 0.10, 0.40, 0.40),
        "0/100": (0.0, 0.0, 0.50, 0.50),
    },
}


def read_nav(path, code):
    raw = path.read_bytes()
    source = raw.decode("utf-8-sig")
    if not re.search(r'fS_code\s*=\s*"' + code + '"', source):
        raise ValueError(f"Fund code mismatch: {path}")
    match = re.search(r"Data_netWorthTrend\s*=\s*(\[.*?\]);", source, re.S)
    if match is None:
        raise ValueError(f"Missing unit NAV history: {path}")
    rows = json.loads(match[1])
    cumulative = re.search(r"Data_ACWorthTrend\s*=\s*(\[.*?\]);", source, re.S)
    accumulated = dict(json.loads(cumulative[1], parse_float=Decimal))
    series = {}
    events = 0
    previous = None
    previous_timestamp = None
    level = 1.0
    shanghai = timezone(timedelta(hours=8))
    for row in rows:
        day = datetime.fromtimestamp(row["x"] / 1000, tz=shanghai).date()
        nav = float(row["y"])
        if not isfinite(nav) or nav <= 0 or (series and day <= next(reversed(series))):
            raise ValueError(f"Invalid NAV or date order: {code} {day}")
        if previous is not None:
            factor = nav / previous
            event = str(row.get("unitMoney") or "").strip()
            if "分红" in event:
                cash = (
                    accumulated[row["x"]]
                    - accumulated[previous_timestamp]
                    - Decimal(str(nav))
                    + Decimal(str(previous))
                )
                if cash <= 0:
                    raise ValueError(f"Invalid cash distribution: {code} {day}")
                factor = (nav + float(cash)) / previous
                if abs((factor - 1) * 100 - float(row["equityReturn"])) > 0.011:
                    raise ValueError(f"Dividend return mismatch: {code} {day}")
            elif any(marker in event for marker in ("折算", "拆分")):
                factor = 1 + float(row["equityReturn"]) / 100
            elif event:
                raise ValueError(f"Unknown NAV event: {code} {day} {event}")
            events += bool(event)
            if not isfinite(factor) or factor <= 0:
                raise ValueError(f"Invalid return factor: {code} {day}")
            level *= factor
        series[day] = level
        previous = nav
        previous_timestamp = row["x"]
    return series, {
        "path": path.relative_to(ROOT).as_posix(),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "start": min(series).isoformat(),
        "end": max(series).isoformat(),
        "observations": len(series),
        "corporate_action_events": events,
    }


def quarter_ends(calendar):
    # Require the calendar to reach the next quarter before treating an end as complete.
    def quarter(day):
        return day.year, (day.month - 1) // 3

    return {
        day
        for day, following in zip(calendar, calendar[1:])
        if quarter(day) != quarter(following)
    }


def rebalance(values, weights, fee):
    """Find the post-fee value such that holdings plus both trade fees self-fund."""
    gross = sum(values)
    net = gross
    while True:
        target = [net * weight for weight in weights]
        turnover = sum(abs(after - before) for after, before in zip(target, values))
        cost = turnover * fee
        if abs(net - (gross - cost)) <= gross * 1e-14:
            return target, turnover, cost
        net = gross - cost


def replay(panel, weights, schedule, fee):
    if (
        len(weights) != len(panel[0][1])
        or any(not isfinite(w) or w < 0 for w in weights)
        or abs(sum(weights) - 1) > 1e-12
        or not 0 <= fee < 1
    ):
        raise ValueError("Invalid target weights or fee")
    values = [CAPITAL * weight for weight in weights]
    curve = [(panel[0][0], CAPITAL)]
    previous = panel[0][1]
    trades = []
    for day, prices in panel[1:]:
        values = [
            value * price / prior
            for value, price, prior in zip(values, prices, previous)
        ]
        if day in schedule:
            targets, turnover, cost = rebalance(values, weights, fee)
            buys = sum(max(0, target - value) for target, value in zip(targets, values))
            sells = sum(
                max(0, value - target) for target, value in zip(targets, values)
            )
            trades.append(
                {
                    "date": day.isoformat(),
                    "buys": buys,
                    "sells": sells,
                    "turnover": turnover,
                    "fee": cost,
                }
            )
            values = targets
        curve.append((day, sum(values)))
        previous = prices
    return curve, trades


def metrics(curve):
    peak = curve[0]
    drawdown, start, trough = 0.0, None, None
    for day, value in curve:
        if value >= peak[1]:
            peak = day, value
        elif (loss := value / peak[1] - 1) < drawdown:
            drawdown, start, trough = loss, peak[0].isoformat(), day.isoformat()
    returns = [cur[1] / prev[1] - 1 for prev, cur in zip(curve, curve[1:])]
    total = curve[-1][1] / curve[0][1] - 1
    years = (curve[-1][0] - curve[0][0]).days / 365.25
    cagr = (1 + total) ** (1 / years) - 1
    vol = stdev(returns) * sqrt(252) if len(returns) >= 2 else 0.0
    return {
        "cagr": cagr,
        "total_return": total,
        "max_drawdown": drawdown,
        "drawdown_peak": start,
        "drawdown_trough": trough,
        "drawdown_on_18000": -drawdown * CAPITAL,
        "annualized_volatility": vol,
        "sharpe": mean(returns) * 252 / vol if vol else None,
        "calmar": cagr / -drawdown if drawdown else None,
    }


def audit():
    histories, sources = zip(*(read_nav(RAW / f"nav_{c}.js", c) for c in CODES))
    dates = sorted(set.intersection(*(set(series) for series in histories)))
    if len(dates) < 3:
        raise ValueError("Four-fund intersection has fewer than three NAV dates")
    panel = [(day, tuple(series[day] for series in histories)) for day in dates]
    raw = CALENDAR.read_bytes()
    calendar = [
        date.fromisoformat(row["date"])
        for row in csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    ]
    if calendar != sorted(set(calendar)):
        raise ValueError("Trading calendar dates are unordered or duplicated")
    outside = sorted(set(dates).difference(calendar))
    uncovered_weekdays = [d for d in outside if d.weekday() < 5]
    if any(d <= calendar[-1] for d in uncovered_weekdays):
        raise ValueError("A common weekday is missing inside the trading calendar")
    if (
        (dates[-1].year, (dates[-1].month - 1) // 3)
        != (calendar[-1].year, (calendar[-1].month - 1) // 3)
        or dates[-1].month % 3 == 0
        and dates[-1].day >= 25
    ):
        raise ValueError("Calendar does not establish quarter-end coverage")
    schedule = {day for day in quarter_ends(calendar) if dates[0] < day <= dates[-1]}
    if not schedule.issubset(dates):
        raise ValueError("At least one exchange quarter-end lacks a common fund NAV")
    standalones = [metrics([(d, p[i]) for d, p in panel]) for i in range(len(CODES))]
    results = {}
    for group, tiers in TIERS.items():
        results[group] = {}
        for label, weights in tiers.items():
            estimate = {
                key: sum(w * m[key] for w, m in zip(weights, standalones))
                for key in ("cagr", "max_drawdown")
            }
            row = {
                "weights": dict(zip(CODES, weights)),
                "actual_equity_weight": sum(weights[:3]),
                "weighted_standalone_estimate": estimate,
            }
            for name, fee in (("zero", 0.0), ("friction", FEE)):
                curve, trades = replay(panel, weights, schedule, fee)
                row[name] = metrics(curve) | {
                    "ending_value": curve[-1][1],
                    "rebalance_count": sum(t["turnover"] > 1e-8 for t in trades),
                    "fee_paid": sum(t["fee"] for t in trades),
                    "quarterly_trades": trades,
                }
            row["terminal_friction_cost"] = (
                row["zero"]["ending_value"] - row["friction"]["ending_value"]
            )
            row["friction_minus_estimate"] = {
                key: row["friction"][key] - value for key, value in estimate.items()
            }
            results[group][label] = row
    return {
        "research_only": True,
        "start": dates[0].isoformat(),
        "end": dates[-1].isoformat(),
        "nav_days": len(dates),
        "trading_days": len(dates) - sum(d.weekday() >= 5 for d in outside),
        "non_trading_nav_dates": [d.isoformat() for d in outside if d.weekday() >= 5],
        "weekday_nav_dates_after_calendar": [d.isoformat() for d in uncovered_weekdays],
        "one_way_fee": FEE,
        "risk_free_rate": 0,
        "capital": CAPITAL,
        "fund_sources": dict(zip(CODES, sources)),
        "calendar": {
            "path": CALENDAR.relative_to(ROOT).as_posix(),
            "sha256": hashlib.sha256(raw).hexdigest(),
        },
        "quarter_ends": [d.isoformat() for d in sorted(schedule)],
        "weight_reference": "c88e2eb off-exchange mapping, 20/20/20/40",
        "results": results,
    }


def markdown(result):
    lines = [
        "# v1.1.0 场外四基金季度配置复核",
        "",
        f"共同区间为 **{result['start']} 至 {result['end']}**，"
        f"含 {result['nav_days']} 个共同净值日和 {result['trading_days']} 个交易日。"
        "020602 决定样本起点。没有填值、代理序列或十年替代回测。",
        "",
        "本地交易日历只读取日期列，用于定位季度最后一个交易日。"
        "2024-06-30 为四只基金均披露净值的周日，保留估值，不触发调仓。"
        "2026-11-30、2026-12-01 为日历文件截止后仍有四只净值的工作日，"
        "计入交易日数。2026Q4 尚未结束。",
        "",
        "仓库将 020602 归为红利低波权益，006961 为唯一债券。"
        "v1.1.0 标签后的场外映射提交 c88e2eb 给出 20/20/20/40。"
        "其余档沿用权益三只等权的配比。下方另列题设逐只权重的结果。",
        "",
        "首日一次建仓 18,000 元，允许碎份额，不收建仓费，不设期末清仓。"
        "先由原持仓计入季末当日涨跌，再按该日净值将仓位重置到目标权重，"
        "余额完全用于持仓和手续费。目标权重从下一估值区间生效。"
        "这是季末净值成交模型，仓库原场外模拟采用季末冻结数量、次日成交。",
        "",
        "使用本地单位净值。现金分红按累计净值与单位净值差额的当日变动推导，"
        "在除息日按净值再投入，并与缓存的日涨幅交叉校验。"
        "拆分和折算事件使用快照所报日涨幅。调仓买卖金额各按 0.15% 收费。",
        "",
        "CAGR 按自然日差除以 365.25 年化。波动率采用相邻共同估值日收益的样本标准差"
        "乘 √252，夏普采用日均收益 × 252 除以年化波动率，无风险利率为零。"
        "回撤日期为高点至谷底，浮亏是最大回撤绝对值乘 18,000 元，"
        "卡玛为 CAGR 除以最大回撤绝对值。调仓次数仅统计实际发生买卖的季度。",
        "",
        "直接费用为逐季手续费之和，终值损耗包含费用对应的后续复利影响。"
        "所有模型均为离线研究。",
    ]
    for group, tiers in result["results"].items():
        lines += [
            "",
            f"## {group}",
            "",
            "| 档位 | 实际股债 | 权重（460300 / 160119 / 020602 / 006961） |",
            "|---|---|---|",
        ]
        for label, row in tiers.items():
            weight = row["actual_equity_weight"]
            actual = f"{weight:.0%}/{1 - weight:.0%}"
            weights = " / ".join(f"{w:.4%}" for w in row["weights"].values())
            lines.append(f"| {label} | {actual} | {weights} |")
        lines += [
            "",
            "| 档位 | 摩擦 | CAGR | 累计 | 最大回撤 | 高点 → 谷底 | 浮亏（元） | "
            "年化波动 | 夏普 | 卡玛 | 调仓 | 手续费（元） | 终值损耗（元） |",
            "|---|---|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for label, row in tiers.items():
            for name, fee_label in (("zero", "零"), ("friction", "0.15% 单边")):
                m = row[name]
                terminal = row["terminal_friction_cost"] if name == "friction" else 0
                lines.append(
                    f"| {label} | {fee_label} | {m['cagr']:.4%} | {m['total_return']:.4%} | "
                    f"{m['max_drawdown']:.4%} | {m['drawdown_peak']} → {m['drawdown_trough']} | "
                    f"{m['drawdown_on_18000']:,.2f} | {m['annualized_volatility']:.4%} | "
                    f"{m['sharpe']:.4f} | {m['calmar']:.4f} | {m['rebalance_count']} | "
                    f"{m['fee_paid']:.2f} | {terminal:.2f} |"
                )
        lines += [
            "",
            "经验量级以同区间各单基金的 CAGR 和最大回撤分别按初始权重直接加权。"
            "峰谷日期可以错开，组合复利和季度调仓也会产生差异。"
            "偏差为含摩擦精算值减估算值，回撤差为正表示实际回撤更浅。",
            "",
            "| 档位 | 估算 CAGR | 精算差（百分点） | 估算最大回撤 | 精算差（百分点） |",
            "|---|---:|---:|---:|---:|",
        ]
        for label, row in tiers.items():
            estimate = row["weighted_standalone_estimate"]
            diff = row["friction_minus_estimate"]
            lines.append(
                f"| {label} | {estimate['cagr']:.4%} | {diff['cagr'] * 100:+.4f} | "
                f"{estimate['max_drawdown']:.4%} | {diff['max_drawdown'] * 100:+.4f} |"
            )
    lines += [
        "",
        "## 数据与复现",
        "",
        "| 基金 | 净值首日 | 净值末日 | 记录数 |",
        "|---|---|---|---:|",
    ]
    for code, source in result["fund_sources"].items():
        lines.append(
            f"| {code} | {source['start']} | {source['end']} | {source['observations']} |"
        )
    lines += [
        "",
        "运行 `python -B -X utf8 scripts/audit_v110_allocation_tiers.py` 可重建本报告。"
        "同名 JSON 列出数据路径与 SHA-256、完整精度指标和逐季度买卖金额及费用。",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    result = audit()
    output = ROOT / "reports/v110_allocation_audit"
    output.with_suffix(".md").write_text(
        markdown(result), encoding="utf-8", newline="\n"
    )
    output.with_suffix(".json").write_text(
        json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
