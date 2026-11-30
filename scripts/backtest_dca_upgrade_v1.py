"""Offline, research-only DCA ablation on unadjusted ETF closing prices."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import backtest_external_filter_v1 as baseline  # noqa: E402
from scripts import build_etf_daily_state as source  # noqa: E402

OUTPUT = ROOT / "reports/dca_upgrade_v1"
FEE = 0.0005
TARGET = 0.70
GROUPS = ("A", "B", "C", "D")


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load_prices() -> pd.DataFrame:
    registry = json.loads(source.REGISTRY.read_text(encoding="utf-8"))
    codes = sorted(str(row["etf_code"]) for row in registry["etfs"])
    if len(codes) != 27 or len(set(codes)) != 27:
        raise ValueError("the registry must contain 27 unique ETFs")
    frame = pd.read_csv(source.PRICES, dtype={"etf_code": str}, parse_dates=["date"])
    frame = frame[frame["etf_code"].isin(codes)]
    if frame.duplicated(["date", "etf_code"]).any():
        raise ValueError("duplicate ETF close")
    prices = frame.pivot(index="date", columns="etf_code", values="close")
    prices = (
        prices.sort_index().reindex(columns=codes).loc[baseline.START : baseline.END]
    )
    if (
        prices.empty
        or prices.index[0].strftime("%Y-%m-%d") != baseline.START
        or prices.index[-1].strftime("%Y-%m-%d") != baseline.END
        or prices.isna().any().any()
        or not np.isfinite(prices.to_numpy(dtype=float)).all()
        or (prices <= 0).any().any()
    ):
        raise ValueError(
            "expected complete positive ETF prices for the requested dates"
        )
    return prices


def load_hedge(
    dates: pd.DatetimeIndex, explicit: Path | None = None, root: Path = ROOT
) -> tuple[np.ndarray, dict[str, Any]]:
    """Use a complete local 511010 close panel, or 0% cash without forward fills."""
    paths: list[Path] = []
    if explicit is not None:
        paths.append(explicit)
    for directory in (root / "data", root / "reports"):
        if directory.exists():
            paths.extend(sorted(directory.rglob("*511010*.csv")))
    paths.append(source.PRICES if root == ROOT else root / "etf_close.csv")
    warnings: list[str] = []
    seen: set[Path] = set()
    for path in paths:
        path = path.resolve()
        if path in seen:
            continue
        seen.add(path)
        try:
            frame = pd.read_csv(path, dtype=str)
            code_col = next(
                (c for c in ("etf_code", "code", "symbol", "基金代码") if c in frame),
                None,
            )
            if code_col:
                valid_code = (
                    frame[code_col]
                    .str.strip()
                    .str.fullmatch(r"(?i)(?:sh|sz)?511010(?:\.(?:sh|sz|0))?")
                )
                frame = frame[valid_code.fillna(False)]
            elif "511010" not in path.stem:
                continue
            date_col = next(
                (c for c in ("date", "日期", "交易日期") if c in frame), None
            )
            close_col = next(
                (c for c in ("close", "收盘", "收盘价") if c in frame), None
            )
            if frame.empty or date_col is None or close_col is None:
                continue
            data = pd.DataFrame(
                {
                    "date": pd.to_datetime(frame[date_col], errors="coerce"),
                    "close": pd.to_numeric(frame[close_col], errors="coerce"),
                }
            ).dropna()
            if data["date"].duplicated().any():
                warnings.append(f"{path}: duplicate dates")
                continue
            close = data.set_index("date")["close"].reindex(dates)
            if (
                close.isna().any()
                or (close <= 0).any()
                or not np.isfinite(close.to_numpy()).all()
            ):
                warnings.append(f"{path}: incomplete or invalid 511010 closes")
                continue
            return close.to_numpy(dtype=float), {
                "asset": "511010",
                "basis": "local ETF exchange close",
                "source": str(path),
                "source_sha256": sha256(path),
                "warnings": warnings,
            }
        except (OSError, ValueError, pd.errors.ParserError) as exc:
            warnings.append(f"{path}: {type(exc).__name__}: {exc}")
    return np.ones(len(dates), dtype=float), {
        "asset": "cash",
        "basis": "0% annual cash; no complete local 511010 close series",
        "source": None,
        "source_sha256": None,
        "warnings": warnings,
    }


def trend_gate(prices: pd.DataFrame, window: int = 60) -> np.ndarray:
    """Return today's execution state using only signals through yesterday."""
    values = prices.to_numpy(dtype=float)
    means = prices.rolling(window, min_periods=window).mean().to_numpy(dtype=float)
    active = np.ones(values.shape[1], dtype=bool)
    result = np.empty(values.shape, dtype=bool)
    below_before = np.zeros(values.shape[1], dtype=bool)
    above_before = np.zeros(values.shape[1], dtype=bool)
    for i, current in enumerate(values):
        result[i] = active
        valid = np.isfinite(means[i])
        below = valid & (current < means[i])
        above = valid & (current >= means[i])
        active[below & below_before] = False
        active[above & above_before] = True
        below_before, above_before = below, above
    return result


def quarterly_signals(dates: pd.DatetimeIndex) -> np.ndarray:
    quarters = dates.year.to_numpy() * 4 + dates.quarter.to_numpy()
    signals = np.zeros(len(dates), dtype=bool)
    signals[:-1] = quarters[:-1] != quarters[1:]
    return signals


def plan_rebalance(
    equity: float,
    safe: float,
    safe_units: float,
    safe_price: float,
    weights: np.ndarray,
    fee: float,
    safe_fee: float,
) -> dict[str, Any] | None:
    """Freeze the quarter-end order using only the current closing prices."""
    total = equity + safe
    if total <= 0 or weights.sum() <= 0:
        return None
    deviation = equity - TARGET * total
    if abs(deviation) <= 1e-10 * total:
        return None
    if deviation > 0:
        cost_fraction = (fee + safe_fee) / (1 + safe_fee)
        notional = deviation / (1 - TARGET * cost_fraction)
        return {"kind": "sell_equity", "fraction": min(notional / equity, 1.0)}
    cost_fraction = (fee + safe_fee) / (1 - safe_fee)
    notional = -deviation / (1 + TARGET * cost_fraction)
    units = min(notional * (1 + fee) / ((1 - safe_fee) * safe_price), safe_units)
    return {
        "kind": "buy_equity",
        "safe_units": units,
        "weights": weights / weights.sum(),
    }


def simulate(
    prices: pd.DataFrame,
    contributions: np.ndarray,
    hedge: np.ndarray,
    group: str,
    *,
    fee: float = FEE,
    hedge_is_etf: bool = False,
) -> dict[str, Any]:
    if group not in GROUPS or not 0 <= fee < 1:
        raise ValueError("invalid group or transaction fee")
    close = prices.to_numpy(dtype=float)
    contributions = np.asarray(contributions, dtype=float)
    hedge = np.asarray(hedge, dtype=float)
    if (
        close.shape != contributions.shape
        or len(hedge) != len(prices)
        or not np.isfinite(close).all()
        or not np.isfinite(hedge).all()
        or not np.isfinite(contributions).all()
        or (close <= 0).any()
        or (hedge <= 0).any()
        or (contributions < 0).any()
        or contributions[0].sum() <= 0
    ):
        raise ValueError("invalid prices, hedge or contribution panel")

    balanced = group in ("B", "D")
    defensive = group in ("C", "D")
    gates = trend_gate(prices) if defensive else np.ones(close.shape, dtype=bool)
    quarter_ends = (
        quarterly_signals(prices.index)
        if balanced
        else np.zeros(len(prices), dtype=bool)
    )
    safe_fee = fee if hedge_is_etf else 0.0
    shares = np.zeros(close.shape[1], dtype=float)
    escrow = np.zeros(close.shape[1], dtype=float)
    core = 0.0
    last_active = np.ones(close.shape[1], dtype=bool)
    pending: dict[str, Any] | None = None
    value = np.zeros(len(prices))
    curve = np.zeros(len(prices))
    equity_values = np.zeros(len(prices))
    core_values = np.zeros(len(prices))
    escrow_values = np.zeros(len(prices))
    costs = np.zeros(len(prices))
    turnover = np.zeros(len(prices))
    exit_count = entry_count = 0
    rebalance_events: list[dict[str, Any]] = []

    for i in range(len(prices)):
        p, hp, active = close[i], hedge[i], gates[i]

        def buy_equity(budgets: np.ndarray) -> None:
            notional = budgets / (1 + fee)
            shares[:] += notional / p
            costs[i] += float((budgets - notional).sum())
            turnover[i] += float(notional.sum())

        def buy_safe(budgets: np.ndarray) -> np.ndarray:
            notional = budgets / (1 + safe_fee)
            costs[i] += float((budgets - notional).sum())
            if hedge_is_etf:
                turnover[i] += float(notional.sum())
            return notional / hp

        def sell_safe(units: np.ndarray) -> np.ndarray:
            notional = units * hp
            costs[i] += float((notional * safe_fee).sum())
            if hedge_is_etf:
                turnover[i] += float(notional.sum())
            return notional * (1 - safe_fee)

        if defensive:
            exits, entries = last_active & ~active, ~last_active & active
            exit_count += int(exits.sum())
            entry_count += int(entries.sum())
            sold = shares * p * exits
            shares[exits] = 0.0
            costs[i] += float(sold.sum() * fee)
            turnover[i] += float(sold.sum())
            escrow += buy_safe(sold * (1 - fee))
            restored = np.where(entries, escrow, 0.0)
            escrow[entries] = 0.0
            buy_equity(sell_safe(restored))

        if pending is not None:
            event = {
                "signal_date": pending["signal_date"],
                "execution_date": str(prices.index[i].date()),
                "kind": pending["kind"],
            }
            if pending["kind"] == "sell_equity":
                sold = shares * p * pending["fraction"]
                shares *= 1 - pending["fraction"]
                costs[i] += float(sold.sum() * fee)
                turnover[i] += float(sold.sum())
                core += float(buy_safe(np.array([sold.sum() * (1 - fee)]))[0])
                event["fraction"] = pending["fraction"]
                event["equity_notional"] = float(sold.sum())
            else:
                weights = pending["weights"] * active
                if weights.sum() > 0:
                    units = min(float(pending["safe_units"]), core)
                    core -= units
                    cash = float(sell_safe(np.array([units]))[0])
                    buy_equity(cash * weights / weights.sum())
                    event["safe_units"] = units
                else:
                    event["skipped"] = "no active ETF"
            rebalance_events.append(event)
            pending = None

        flow = contributions[i]
        equity_budget = flow * (TARGET if balanced else 1.0)
        if balanced:
            core += float(buy_safe(np.array([flow.sum() * (1 - TARGET)]))[0])
        buy_equity(np.where(active, equity_budget, 0.0))
        escrow += buy_safe(np.where(active, 0.0, equity_budget))

        equity_values[i] = float(np.dot(shares, p))
        core_values[i] = core * hp
        escrow_values[i] = float(escrow.sum() * hp)
        value[i] = equity_values[i] + core_values[i] + escrow_values[i]
        if value[i] <= 0:
            raise ValueError("portfolio value must remain positive")
        curve[i] = (
            value[i] / flow.sum()
            if i == 0
            else curve[i - 1] * (value[i] - flow.sum()) / value[i - 1]
        )
        if curve[i] <= 0:
            raise ValueError("invalid time-weighted return")

        if quarter_ends[i]:
            weights = contributions[i] * active
            if weights.sum() <= 0:
                weights = shares * p * active
            pending = plan_rebalance(
                equity_values[i], core_values[i], core, hp, weights, fee, safe_fee
            )
            if pending is not None:
                pending["signal_date"] = str(prices.index[i].date())
        last_active = active.copy()

    return {
        "curve": curve,
        "portfolio": value,
        "equity": equity_values,
        "core_safe": core_values,
        "defensive_safe": escrow_values,
        "costs": costs,
        "turnover": turnover,
        "active": gates,
        "trend_exits": exit_count,
        "trend_entries": entry_count,
        "rebalance_events": rebalance_events,
    }


def metrics(
    run: dict[str, Any], days: pd.DatetimeIndex, contributions: np.ndarray
) -> dict[str, Any]:
    curve = run["curve"]
    years = (days[-1] - days[0]).days / 365.25
    total = float(curve[-1] - 1)
    annual = float(curve[-1] ** (1 / years) - 1)
    daily = curve[1:] / curve[:-1] - 1
    std = float(np.std(daily, ddof=1))
    series = np.r_[1.0, curve]
    drawdown = float(np.min(series / np.maximum.accumulate(series) - 1))
    fees = float(run["costs"].sum())
    return {
        "total_return": total,
        "annual_return": annual,
        "sharpe": float(np.mean(daily) / std * math.sqrt(252)) if std > 0 else None,
        "max_drawdown": drawdown,
        "calmar": annual / abs(drawdown) if drawdown < 0 else None,
        "annual_turnover": float(
            run["turnover"].sum() / np.mean(run["portfolio"]) / years
        ),
        "transaction_cost_amount": fees,
        "transaction_cost_pct_contributions": fees / float(contributions.sum()),
        "contributions": float(contributions.sum()),
        "trend_exits": run["trend_exits"],
        "trend_entries": run["trend_entries"],
        "rebalance_executions": len(run["rebalance_events"]),
    }


def annual_metrics(
    curve: np.ndarray, days: pd.DatetimeIndex
) -> dict[str, dict[str, float]]:
    result: dict[str, dict[str, float]] = {}
    for year in sorted(set(days.year)):
        loc = np.flatnonzero(days.year == year)
        first, last = int(loc[0]), int(loc[-1])
        prior = 1.0 if first == 0 else float(curve[first - 1])
        year_curve = np.r_[prior, curve[first : last + 1]]
        result[str(year)] = {
            "return": float(year_curve[-1] / prior - 1),
            "max_drawdown": float(
                np.min(year_curve / np.maximum.accumulate(year_curve) - 1)
            ),
        }
    return result


def pct(value: float | None) -> str:
    return "—" if value is None else f"{value:.2%}"


def number(value: float | None) -> str:
    return "—" if value is None else f"{value:.3f}"


def render(report: dict[str, Any]) -> str:
    hedge_label = (
        "现金，年化 0%（本地 511010 行情不完整）"
        if report["hedge"]["asset"] == "cash"
        else "511010 国债 ETF 本地交易所收盘价"
    )
    lines = [
        "# DCA 结构与趋势升级：离线消融回测",
        "",
        "仅供研究；`BACKTEST_CREDIBILITY_BLOCKED`，不改变 Gate 或原策略。",
        f"样本：{report['start']} 至 {report['end']}，{report['etf_count']} 只 ETF、{report['trading_days']} 个交易日。",
        f"避险资产：{hedge_label}。",
        "行业 ETF 行情为未复权交易所收盘价，不含分红；历史选池存在事后选择，不能作为获准净值或生产回测证据。",
        "原 DCA 的每日投入序列保持一致；手续费/滑点为每笔 ETF 成交单边 0.05%，现金不收交易费。",
        "均线在 T 收盘计算，连续两日触发的切换及季度末再平衡订单均在下一交易日收盘执行；再平衡份额按 T 价格预先确定，执行价变化可能造成目标配比偏离。",
        "D 组将趋势防守资金单独隔离，70/30 再平衡只作用于未防守的股票资金与基础避险资金；停投期间的对应资金暂存在避险资产，恢复时重新投入。",
        "累计收益为现金流调整后的时间加权收益；换手率为年度化双边成交额除以平均每日资产；累计成本为实付费用及其占全部投入的比例。",
        "",
        "## 全区间",
        "",
        "| 组别 | 累计收益 | 年化收益 | Sharpe | 最大回撤 | Calmar | 年均换手率 | 累计交易成本（金额 / 投入比例） |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for group in GROUPS:
        m = report["groups"][group]["metrics"]
        lines.append(
            f"| {group} | {pct(m['total_return'])} | {pct(m['annual_return'])} | {number(m['sharpe'])} | {pct(m['max_drawdown'])} | {number(m['calmar'])} | {pct(m['annual_turnover'])} | {m['transaction_cost_amount']:.2f} / {pct(m['transaction_cost_pct_contributions'])} |"
        )
    lines += [
        "",
        "## 年度收益 / 年内最大回撤",
        "",
        "| 组别 | 2023 | 2024 | 2025 | 2026 YTD（至 11-27） |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for group in GROUPS:
        years = report["groups"][group]["annual"]
        cells = [
            f"{pct(years[y]['return'])} / {pct(years[y]['max_drawdown'])}"
            for y in ("2023", "2024", "2025", "2026")
        ]
        lines.append(f"| {group} | {' | '.join(cells)} |")
    a_2025 = report["groups"]["A"]["annual"]["2025"]["return"]
    a_drawdown = report["groups"]["A"]["annual"]["2026"]["max_drawdown"]
    if a_2025 > 0:
        retention = [
            report["groups"][g]["annual"]["2025"]["return"] / a_2025
            for g in ("B", "C", "D")
        ]
        improvement = [
            (report["groups"][g]["annual"]["2026"]["max_drawdown"] - a_drawdown) * 100
            for g in ("B", "C", "D")
        ]
        lines += [
            "",
            f"2025 年收益相对 A 的比例：B {pct(retention[0])}、C {pct(retention[1])}、D {pct(retention[2])}。2026 年内最大回撤相对 A 分别减小 {improvement[0]:.2f}、{improvement[1]:.2f}、{improvement[2]:.2f} 个百分点。",
        ]
    lines += [
        "",
        "年度收益和回撤均从上一年末的时间加权净值起算；首年从 1 起算。",
        f"无成本基线复核：累计 {pct(report['baseline_no_cost']['total_return'])}，最大回撤 {pct(report['baseline_no_cost']['max_drawdown'])}。",
        f"避险数据检查：{'; '.join(report['hedge']['warnings']) or '无额外警告'}。",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--hedge-csv", type=Path, help="optional local 511010 close CSV"
    )
    args = parser.parse_args()
    if any((OUTPUT / name).exists() for name in ("summary.md", "summary.json")):
        raise FileExistsError(f"refusing to overwrite existing outputs in {OUTPUT}")
    prices = load_prices()
    hedge, hedge_info = load_hedge(prices.index, args.hedge_csv)
    amounts = baseline.prepare_dca(prices)
    old_curve = baseline.dca_curve(prices.to_numpy(dtype=float), amounts)
    old_metrics = baseline.metrics(old_curve, prices.index)
    runs = {
        group: simulate(
            prices, amounts, hedge, group, hedge_is_etf=hedge_info["asset"] == "511010"
        )
        for group in GROUPS
    }
    no_fee_a = simulate(
        prices, amounts, hedge, "A", fee=0, hedge_is_etf=hedge_info["asset"] == "511010"
    )
    if not np.allclose(no_fee_a["curve"], old_curve, rtol=1e-10, atol=1e-12):
        raise AssertionError("no-cost Group A does not match the existing DCA baseline")
    if (
        abs(old_metrics["total_return"] - (-0.0958)) > 0.0001
        or abs(old_metrics["max_drawdown"] - (-0.3416)) > 0.0001
    ):
        raise AssertionError(
            "existing DCA baseline differs from the previously reported reference"
        )
    report: dict[str, Any] = {
        "schema": "dca_upgrade_v1",
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
        "backtest_credibility": "BACKTEST_CREDIBILITY_BLOCKED",
        "start": baseline.START,
        "end": baseline.END,
        "etf_count": len(prices.columns),
        "trading_days": len(prices),
        "etf_codes": list(prices.columns),
        "price_basis": "unadjusted ETF exchange close; distributions omitted",
        "prices_sha256": sha256(source.PRICES),
        "registry_sha256": sha256(source.REGISTRY),
        "hedge": hedge_info,
        "fee_one_way": FEE,
        "signal_timing": "T close signals and fixed quarter-end order sizing, execution at next trading-day close",
        "baseline_no_cost": old_metrics,
        "groups": {},
    }
    for group in GROUPS:
        run = runs[group]
        no_fee = (
            no_fee_a
            if group == "A"
            else simulate(
                prices,
                amounts,
                hedge,
                group,
                fee=0,
                hedge_is_etf=hedge_info["asset"] == "511010",
            )
        )
        item = {
            "metrics": metrics(run, prices.index, amounts),
            "annual": annual_metrics(run["curve"], prices.index),
            "no_fee_total_return": float(no_fee["curve"][-1] - 1),
            "return_drag_vs_no_fee": float(no_fee["curve"][-1] - run["curve"][-1]),
            "rebalance_events": run["rebalance_events"],
            "daily": [
                {
                    "date": str(day.date()),
                    "twr": float(run["curve"][i]),
                    "portfolio": float(run["portfolio"][i]),
                    "equity": float(run["equity"][i]),
                    "core_safe": float(run["core_safe"][i]),
                    "defensive_safe": float(run["defensive_safe"][i]),
                    "flow": float(amounts[i].sum()),
                    "transaction_cost": float(run["costs"][i]),
                    "turnover_notional": float(run["turnover"][i]),
                    "active_etfs": int(run["active"][i].sum()),
                }
                for i, day in enumerate(prices.index)
            ],
        }
        report["groups"][group] = item
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "summary.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    (OUTPUT / "summary.md").write_text(render(report), encoding="utf-8")
    print(
        f"Wrote {OUTPUT}; hedge={hedge_info['asset']}; ETFs={len(prices.columns)}; days={len(prices)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
