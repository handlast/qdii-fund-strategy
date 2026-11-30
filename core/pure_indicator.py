"""Pure unit-NAV indicators and next-real-NAV execution for research only.

This module deliberately has no dependency on the factor registry, factor
cache, Gate state, or the production trading engine.  It consumes only
``date,unit_nav`` observations and never creates dates or prices.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd


CORE_INDICATORS = (
    "rsi_14",
    "macd",
    "macd_signal",
    "ema_12",
    "ema_26",
    "roc_12",
    "momentum_20",
    "momentum_60",
    "bollinger_z_20",
    "bollinger_width_20",
)
RISK_INDICATORS = (
    "volatility_20",
    "volatility_60",
    "downside_volatility_60",
    "drawdown_60",
    "drawdown_252",
    "return_consistency_60",
)
UNAVAILABLE_INDICATORS = {
    "efi": "unavailable: volume is absent from unit NAV input",
    "adx": "unavailable: high/low prices are absent from unit NAV input",
    "jdx": "unavailable: high/low prices are absent from unit NAV input",
}
FORBIDDEN_INPUT_COLUMNS = frozenset({"acc_nav", "adjusted_nav"})
WARMUP_OBSERVATIONS = 252
ANNUALIZATION = math.sqrt(252.0)


@dataclass(frozen=True)
class NavQuality:
    row_count: int
    coverage_start: str
    coverage_end: str
    leading_gap_days: int | None
    excluded_leading_gap: bool
    usable_start: str
    internal_gap_count: int
    max_internal_gap_days: int
    full_history_quality: str
    baseline_ready_start: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "row_count": self.row_count,
            "coverage_start": self.coverage_start,
            "coverage_end": self.coverage_end,
            "leading_gap_days": self.leading_gap_days,
            "excluded_leading_gap": self.excluded_leading_gap,
            "usable_start": self.usable_start,
            "internal_gap_count": self.internal_gap_count,
            "max_internal_gap_days": self.max_internal_gap_days,
            "full_history_quality": self.full_history_quality,
            "baseline_ready_start": self.baseline_ready_start,
        }


def normalize_unit_nav(frame: pd.DataFrame, *, context: str = "unit_nav") -> pd.DataFrame:
    """Validate a unit-NAV-only frame without filling, dropping, or merging rows."""

    if not isinstance(frame, pd.DataFrame):
        raise TypeError(f"{context}: expected pandas.DataFrame")
    missing = {"date", "unit_nav"} - set(frame.columns)
    if missing:
        raise ValueError(f"{context}: missing required columns {sorted(missing)}")
    forbidden = sorted(FORBIDDEN_INPUT_COLUMNS.intersection(frame.columns))
    if forbidden:
        raise ValueError(f"{context}: forbidden NAV columns present: {forbidden}")

    out = frame[["date", "unit_nav"]].copy()
    out["date"] = pd.to_datetime(out["date"], errors="coerce").dt.normalize()
    if out["date"].isna().any():
        raise ValueError(f"{context}: date contains null or unparseable values")
    out["unit_nav"] = pd.to_numeric(out["unit_nav"], errors="coerce")
    values = out["unit_nav"].to_numpy(dtype=float)
    if (~np.isfinite(values)).any() or (values <= 0).any():
        raise ValueError(f"{context}: unit_nav must be finite and strictly positive")
    if out["date"].duplicated().any():
        dates = out.loc[out["date"].duplicated(keep=False), "date"].dt.strftime("%Y-%m-%d")
        raise ValueError(f"{context}: duplicate dates: {sorted(set(dates))[:5]}")

    attrs = dict(frame.attrs)
    out = out.sort_values("date").reset_index(drop=True)
    out.attrs.update(attrs)
    out.attrs["input_columns"] = ["date", "unit_nav"]
    out.attrs["nav_basis"] = "unit_nav"
    out.attrs["research_only"] = True
    return out


def summarize_nav_quality(frame: pd.DataFrame) -> NavQuality:
    """Describe gaps while preserving every observed row."""

    nav = normalize_unit_nav(frame, context="quality")
    dates = nav["date"]
    gaps = dates.diff().dt.days
    leading_gap = int(gaps.iloc[1]) if len(gaps) > 1 else None
    excluded = leading_gap is not None and leading_gap > 45
    usable_start_pos = 1 if excluded else 0
    usable_start = dates.iloc[usable_start_pos]
    internal_gaps = gaps.iloc[2:] if excluded else gaps.iloc[1:]
    internal_gap_values = internal_gaps[internal_gaps > 45]
    usable_count = pd.Series(
        np.arange(len(nav)) - usable_start_pos + 1,
        index=nav.index,
    )
    ready = nav.loc[(usable_count >= WARMUP_OBSERVATIONS).to_numpy()]
    baseline_start = ready["date"].iloc[0] if not ready.empty else None
    if excluded:
        full_history_quality = "blocked_leading_gap"
    elif not internal_gap_values.empty:
        full_history_quality = "blocked_internal_gap"
    else:
        full_history_quality = "pass"
    return NavQuality(
        row_count=len(nav),
        coverage_start=dates.iloc[0].strftime("%Y-%m-%d"),
        coverage_end=dates.iloc[-1].strftime("%Y-%m-%d"),
        leading_gap_days=leading_gap,
        excluded_leading_gap=excluded,
        usable_start=usable_start.strftime("%Y-%m-%d"),
        internal_gap_count=int(len(internal_gap_values)),
        max_internal_gap_days=int(internal_gap_values.max()) if not internal_gap_values.empty else 0,
        full_history_quality=full_history_quality,
        baseline_ready_start=(baseline_start.strftime("%Y-%m-%d") if baseline_start is not None else None),
    )


def _rsi(series: pd.Series, period: int) -> pd.Series:
    delta = series.diff()
    gains = delta.clip(lower=0.0)
    losses = -delta.clip(upper=0.0)
    average_gain = gains.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    average_loss = losses.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    relative_strength = average_gain / average_loss.replace(0.0, np.nan)
    result = 100.0 - 100.0 / (1.0 + relative_strength)
    both_zero = (average_gain == 0.0) & (average_loss == 0.0)
    result = result.mask((average_loss == 0.0) & (average_gain > 0.0), 100.0)
    result = result.mask((average_gain == 0.0) & (average_loss > 0.0), 0.0)
    result = result.mask(both_zero, 50.0)
    return result


def compute_pure_indicators(frame: pd.DataFrame) -> pd.DataFrame:
    """Calculate the fixed v1 indicator set from unit NAV only.

    The first observation after a declared leading gap starts a fresh series;
    the long gap return is not fed into any indicator.  No calendar dates are
    inserted and no missing value is forward-filled.
    """

    nav = normalize_unit_nav(frame)
    quality = summarize_nav_quality(nav)
    out = nav.copy()
    usable = out["date"] >= pd.Timestamp(quality.usable_start)
    price = out["unit_nav"].where(usable)
    returns = price.pct_change(fill_method=None)

    out["ema_12"] = price.ewm(span=12, adjust=False, min_periods=12).mean()
    out["ema_26"] = price.ewm(span=26, adjust=False, min_periods=26).mean()
    out["macd"] = out["ema_12"] - out["ema_26"]
    out["macd_signal"] = out["macd"].ewm(span=9, adjust=False, min_periods=9).mean()
    out["rsi_14"] = _rsi(price, 14)
    out["roc_12"] = price / price.shift(12) - 1.0
    out["momentum_20"] = price / price.shift(20) - 1.0
    out["momentum_60"] = price / price.shift(60) - 1.0

    mean20 = price.rolling(20, min_periods=20).mean()
    std20 = price.rolling(20, min_periods=20).std(ddof=0)
    out["bollinger_z_20"] = (price - mean20) / std20.replace(0.0, np.nan)
    out["bollinger_width_20"] = (4.0 * std20 / mean20.replace(0.0, np.nan)).where(mean20 != 0)

    out["volatility_20"] = returns.rolling(20, min_periods=20).std(ddof=1) * ANNUALIZATION
    out["volatility_60"] = returns.rolling(60, min_periods=60).std(ddof=1) * ANNUALIZATION
    downside_squared = returns.clip(upper=0.0).pow(2)
    out["downside_volatility_60"] = (
        downside_squared.rolling(60, min_periods=60).mean().pow(0.5) * ANNUALIZATION
    )
    out["drawdown_60"] = price / price.rolling(60, min_periods=1).max() - 1.0
    out["drawdown_252"] = price / price.rolling(252, min_periods=1).max() - 1.0
    out["return_consistency_60"] = returns.gt(0).rolling(60, min_periods=60).mean()

    usable_count = pd.Series(np.where(usable, np.arange(len(out)) - int(usable.idxmax()) + 1, 0))
    out["baseline_ready"] = usable_count >= WARMUP_OBSERVATIONS
    out.loc[~usable, list(CORE_INDICATORS) + list(RISK_INDICATORS)] = np.nan
    out.attrs.update(nav.attrs)
    out.attrs["quality"] = quality.as_dict()
    out.attrs["indicator_set"] = list(CORE_INDICATORS + RISK_INDICATORS)
    out.attrs["unavailable_indicators"] = dict(UNAVAILABLE_INDICATORS)
    return out


def _signal_component(value: object, *, positive: bool, negative: bool) -> int:
    if pd.isna(value):
        return 0
    if positive:
        return 1
    if negative:
        return -1
    return 0


def generate_signals(indicators: pd.DataFrame) -> pd.DataFrame:
    """Apply the fixed v1 score and action thresholds without optimization."""

    required = {"date", "unit_nav", "baseline_ready", *CORE_INDICATORS}
    missing = required - set(indicators.columns)
    if missing:
        raise ValueError(f"signals: missing indicator columns {sorted(missing)}")
    out = indicators[["date", "unit_nav", "baseline_ready"]].copy()
    component_rows: list[dict[str, int]] = []
    actions: list[str] = []
    statuses: list[str] = []
    for row in indicators.itertuples(index=False):
        baseline_ready = bool(getattr(row, "baseline_ready"))
        components = {
            "rsi_score": _signal_component(
                getattr(row, "rsi_14"),
                positive=getattr(row, "rsi_14") < 30 if pd.notna(getattr(row, "rsi_14")) else False,
                negative=getattr(row, "rsi_14") > 70 if pd.notna(getattr(row, "rsi_14")) else False,
            ),
            "macd_score": _signal_component(getattr(row, "macd"), positive=False, negative=False),
            "ema_score": _signal_component(getattr(row, "ema_12"), positive=False, negative=False),
            "roc_score": _signal_component(getattr(row, "roc_12"), positive=getattr(row, "roc_12") > 0 if pd.notna(getattr(row, "roc_12")) else False, negative=getattr(row, "roc_12") < 0 if pd.notna(getattr(row, "roc_12")) else False),
            "momentum_20_score": _signal_component(getattr(row, "momentum_20"), positive=getattr(row, "momentum_20") > 0 if pd.notna(getattr(row, "momentum_20")) else False, negative=getattr(row, "momentum_20") < 0 if pd.notna(getattr(row, "momentum_20")) else False),
            "momentum_60_score": _signal_component(getattr(row, "momentum_60"), positive=getattr(row, "momentum_60") > 0 if pd.notna(getattr(row, "momentum_60")) else False, negative=getattr(row, "momentum_60") < 0 if pd.notna(getattr(row, "momentum_60")) else False),
            "bollinger_score": _signal_component(getattr(row, "bollinger_z_20"), positive=getattr(row, "bollinger_z_20") < -1 if pd.notna(getattr(row, "bollinger_z_20")) else False, negative=getattr(row, "bollinger_z_20") > 1 if pd.notna(getattr(row, "bollinger_z_20")) else False),
        }
        if pd.notna(getattr(row, "macd")) and pd.notna(getattr(row, "macd_signal")):
            components["macd_score"] = int(np.sign(getattr(row, "macd") - getattr(row, "macd_signal")))
        if pd.notna(getattr(row, "ema_12")) and pd.notna(getattr(row, "ema_26")):
            components["ema_score"] = int(np.sign(getattr(row, "ema_12") - getattr(row, "ema_26")))
        score = sum(components.values())
        if not baseline_ready:
            action, status = "hold", "warmup"
        elif score >= 3:
            action, status = "buy", "ready"
        elif score <= -3:
            action, status = "sell", "ready"
        else:
            action, status = "hold", "ready"
        component_rows.append(components | {"signal_score": score})
        actions.append(action)
        statuses.append(status)
    components_df = pd.DataFrame(component_rows, index=out.index)
    out = pd.concat([out, components_df], axis=1)
    out["action"] = actions
    out["signal_status"] = statuses
    out.attrs.update(indicators.attrs)
    out.attrs["signal_rule"] = {
        "buy_threshold": 3,
        "sell_threshold": -3,
        "risk_indicators_affect_action": False,
    }
    return out


def _metrics(history: pd.DataFrame, trades: list[dict[str, Any]], initial_cash: float) -> dict[str, Any]:
    values = pd.to_numeric(history["portfolio_value"], errors="coerce")
    returns = values.pct_change(fill_method=None).dropna()
    drawdown = values / values.cummax() - 1.0
    vol = float(returns.std(ddof=1) * ANNUALIZATION) if len(returns) > 1 else 0.0
    sharpe = float(returns.mean() / returns.std(ddof=1) * ANNUALIZATION) if len(returns) > 1 and returns.std(ddof=1) > 0 else 0.0
    sells = [t for t in trades if t.get("action") == "sell" and t.get("status") == "executed"]
    wins = sum(float(t.get("pnl", 0.0)) > 0 for t in sells)
    return {
        "initial_cash": initial_cash,
        "final_value": float(values.iloc[-1]) if len(values) else initial_cash,
        "total_return": float(values.iloc[-1] / initial_cash - 1.0) if len(values) and initial_cash else 0.0,
        "annualized_volatility": vol,
        "sharpe_zero_rf": sharpe,
        "max_drawdown": float(drawdown.min()) if len(drawdown) else 0.0,
        "trade_count": sum(t.get("status") == "executed" for t in trades),
        "sell_trade_count": len(sells),
        "win_rate": float(wins / len(sells)) if sells else None,
    }


def _period_frame(history: pd.DataFrame, start: str | None, end: str | None) -> pd.DataFrame:
    """Select an inclusive observed-date period without creating dates."""

    frame = history.copy()
    dates = pd.to_datetime(frame["date"], errors="coerce").dt.normalize()
    if dates.isna().any():
        raise ValueError("period history contains an invalid date")
    mask = pd.Series(True, index=frame.index)
    if start is not None:
        mask &= dates >= pd.Timestamp(start).normalize()
    if end is not None:
        mask &= dates <= pd.Timestamp(end).normalize()
    frame = frame.loc[mask].copy()
    frame["date"] = dates.loc[frame.index]
    return frame.reset_index(drop=True)


def summarize_periods(
    history: pd.DataFrame,
    trades: list[dict[str, Any]],
    periods: Mapping[str, tuple[str | None, str | None]],
) -> dict[str, dict[str, Any]]:
    """Calculate fixed-period metrics from an already simulated portfolio.

    Periods are inclusive and use only observed portfolio rows.  A period's
    initial value is its first observed portfolio value, so slicing never
    pretends that a trade or NAV existed on an unobserved calendar date.
    """

    out: dict[str, dict[str, Any]] = {}
    trade_dates = {
        id(trade): pd.Timestamp(trade["execution_date"]).normalize()
        for trade in trades
        if trade.get("status") == "executed" and trade.get("execution_date")
    }
    for name, (start, end) in periods.items():
        selected = _period_frame(history, start, end)
        if selected.empty:
            out[name] = {
                "status": "no_observations",
                "observed_start": None,
                "observed_end": None,
                "metrics": None,
            }
            continue
        first = selected["date"].iloc[0].strftime("%Y-%m-%d")
        last = selected["date"].iloc[-1].strftime("%Y-%m-%d")
        start_ts = selected["date"].iloc[0]
        end_ts = selected["date"].iloc[-1]
        trade_start = pd.Timestamp(start).normalize() if start is not None else start_ts
        trade_end = pd.Timestamp(end).normalize() if end is not None else end_ts
        period_trades = [
            trade for trade in trades
            if id(trade) in trade_dates and trade_start <= trade_dates[id(trade)] <= trade_end
        ]
        metrics = _metrics(
            selected,
            period_trades,
            float(selected["portfolio_value"].iloc[0]),
        )
        metrics["period_start_value"] = float(selected["portfolio_value"].iloc[0])
        out[name] = {
            "status": "observed",
            "observed_start": first,
            "observed_end": last,
            "metrics": metrics,
        }
    return out


def buy_and_hold_portfolio(nav: pd.DataFrame, *, initial_cash: float) -> pd.DataFrame:
    """Build a no-cost buy-and-hold benchmark on the first real NAV."""

    prices = normalize_unit_nav(nav)
    first_price = float(prices["unit_nav"].iloc[0])
    shares = initial_cash / first_price
    return pd.DataFrame({
        "date": prices["date"].dt.strftime("%Y-%m-%d"),
        "cash": 0.0,
        "shares": shares,
        "unit_nav": prices["unit_nav"].astype(float),
        "portfolio_value": prices["unit_nav"].astype(float) * shares,
    })


def cash_portfolio(nav: pd.DataFrame, *, initial_cash: float) -> pd.DataFrame:
    """Build a constant-cash baseline on the observed NAV dates."""

    prices = normalize_unit_nav(nav)
    return pd.DataFrame({
        "date": prices["date"].dt.strftime("%Y-%m-%d"),
        "cash": float(initial_cash),
        "shares": 0.0,
        "unit_nav": prices["unit_nav"].astype(float),
        "portfolio_value": float(initial_cash),
    })


def execute_next_real_nav(
    nav: pd.DataFrame,
    signals: pd.DataFrame,
    *,
    initial_cash: float = 100_000.0,
    buy_cost_bps: float = 0.0,
    sell_cost_bps: float = 0.0,
    trade_fraction: float = 0.25,
) -> dict[str, Any]:
    """Execute each action at the first observed NAV strictly after its date."""

    if not 0 <= trade_fraction <= 1:
        raise ValueError("trade_fraction must be between 0 and 1")
    prices = normalize_unit_nav(nav)
    signal_rows = signals.sort_values("date").reset_index(drop=True).copy()
    signal_rows["date"] = pd.to_datetime(signal_rows["date"], errors="coerce").dt.normalize()
    if signal_rows["date"].isna().any():
        raise ValueError("signals: date contains null or unparseable values")
    dates = prices["date"].to_numpy(dtype="datetime64[ns]")
    nav_values = prices["unit_nav"].to_numpy(dtype=float)
    cash = float(initial_cash)
    shares = 0.0
    entry_cost = 0.0
    ledger: list[dict[str, Any]] = []
    pending_execution_date: pd.Timestamp | None = None
    for row in signal_rows.itertuples(index=False):
        action = str(getattr(row, "action", "hold"))
        signal_date = pd.Timestamp(getattr(row, "date")).normalize()
        if action not in {"buy", "sell"}:
            continue
        row_trade_fraction = float(getattr(row, "trade_fraction", trade_fraction))
        if not 0 <= row_trade_fraction <= 1:
            raise ValueError("signal trade_fraction must be between 0 and 1")
        execution_index = int(np.searchsorted(dates, signal_date.to_datetime64(), side="right"))
        record: dict[str, Any] = {
            "signal_date": signal_date.strftime("%Y-%m-%d"),
            "action": action,
            "signal_score": int(getattr(row, "signal_score", 0)),
            "execution_date": None,
            "execution_nav": None,
            "trade_fraction": row_trade_fraction,
            "status": "not_executed_no_future_nav",
            "pnl": None,
        }
        if execution_index >= len(nav_values):
            ledger.append(record)
            continue
        execution_date = pd.Timestamp(dates[execution_index])
        price = float(nav_values[execution_index])
        record.update({"execution_date": execution_date.strftime("%Y-%m-%d"), "execution_nav": price})
        if pending_execution_date is not None and signal_date < pending_execution_date:
            record["status"] = "skipped_pending_signal"
            ledger.append(record)
            continue
        pending_execution_date = None
        if action == "buy":
            if shares > 0 or cash <= 0:
                record["status"] = "skipped_existing_position" if shares > 0 else "skipped_no_cash"
            else:
                notional = cash * row_trade_fraction
                fee = notional * buy_cost_bps / 10_000.0
                if notional + fee > cash:
                    notional = cash / (1.0 + buy_cost_bps / 10_000.0)
                    fee = notional * buy_cost_bps / 10_000.0
                shares = notional / price
                cash -= notional + fee
                entry_cost = notional + fee
                pending_execution_date = execution_date
                record.update({"status": "executed", "shares": shares, "fee": fee, "pnl": None})
        else:
            if shares <= 0:
                record["status"] = "skipped_no_position"
            else:
                gross = shares * price
                fee = gross * sell_cost_bps / 10_000.0
                proceeds = gross - fee
                pnl = proceeds - entry_cost
                cash += proceeds
                record.update({"status": "executed", "shares": shares, "fee": fee, "pnl": pnl})
                shares = 0.0
                entry_cost = 0.0
                pending_execution_date = execution_date
        ledger.append(record)

    # Re-run the compact state transition on actual NAV dates for auditable
    # positions.  Trades are sparse, so accumulate their cash/share deltas and
    # build the same daily history without a nested trade-by-date loop.
    nav_dates = prices["date"].to_numpy(dtype="datetime64[ns]")
    nav_values = prices["unit_nav"].to_numpy(dtype=float)
    cash_deltas = np.zeros(len(prices), dtype=float)
    share_deltas = np.zeros(len(prices), dtype=float)
    for trade in ledger:
        if trade["status"] != "executed":
            continue
        execution_index = int(
            np.searchsorted(
                nav_dates,
                pd.Timestamp(trade["execution_date"]).to_datetime64(),
                side="left",
            )
        )
        if execution_index >= len(nav_dates):
            continue
        shares_traded = float(trade["shares"])
        execution_nav = float(trade["execution_nav"])
        fee = float(trade.get("fee", 0.0))
        if trade["action"] == "buy":
            share_deltas[execution_index] += shares_traded
            cash_deltas[execution_index] -= shares_traded * execution_nav + fee
        elif trade["action"] == "sell":
            share_deltas[execution_index] -= shares_traded
            cash_deltas[execution_index] += shares_traded * execution_nav - fee
    shares_path = np.cumsum(share_deltas)
    cash_path = float(initial_cash) + np.cumsum(cash_deltas)
    history = pd.DataFrame(
        {
            "date": prices["date"].dt.strftime("%Y-%m-%d"),
            "cash": cash_path,
            "shares": shares_path,
            "unit_nav": nav_values,
            "portfolio_value": cash_path + shares_path * nav_values,
        }
    )
    return {
        "ledger": ledger,
        "portfolio": history,
        "metrics": _metrics(history, ledger, initial_cash),
        "assumptions": {
            "execution_rule": "signal_date_then_first_real_nav_strictly_later",
            "buy_cost_bps": buy_cost_bps,
            "sell_cost_bps": sell_cost_bps,
            "trade_fraction": trade_fraction,
            "signal_budget_column": "trade_fraction" if "trade_fraction" in signal_rows.columns else None,
            "uses_same_day_execution": False,
            "fills_missing_nav": False,
        },
    }


def execute_accumulate_next_real_nav(
    nav: pd.DataFrame,
    signals: pd.DataFrame,
    *,
    initial_cash: float = 100_000.0,
    buy_cost_bps: float = 0.0,
    sell_cost_bps: float = 0.0,
    trade_fraction: float = 0.25,
) -> dict[str, Any]:
    """Accumulate on buy signals at the next real NAV and never sell."""

    if not 0 <= trade_fraction <= 1:
        raise ValueError("trade_fraction must be between 0 and 1")
    prices = normalize_unit_nav(nav)
    signal_rows = signals.sort_values("date").reset_index(drop=True).copy()
    signal_rows["date"] = pd.to_datetime(signal_rows["date"], errors="coerce").dt.normalize()
    if signal_rows["date"].isna().any():
        raise ValueError("signals: date contains null or unparseable values")
    dates = prices["date"].to_numpy(dtype="datetime64[ns]")
    nav_values = prices["unit_nav"].to_numpy(dtype=float)
    cash = float(initial_cash)
    shares = 0.0
    ledger: list[dict[str, Any]] = []
    pending_execution_date: pd.Timestamp | None = None
    for row in signal_rows.itertuples(index=False):
        action = str(getattr(row, "action", "hold"))
        if action not in {"buy", "sell"}:
            continue
        signal_date = pd.Timestamp(getattr(row, "date")).normalize()
        row_trade_fraction = float(getattr(row, "trade_fraction", trade_fraction))
        if not 0 <= row_trade_fraction <= 1:
            raise ValueError("signal trade_fraction must be between 0 and 1")
        execution_index = int(np.searchsorted(dates, signal_date.to_datetime64(), side="right"))
        record: dict[str, Any] = {
            "signal_date": signal_date.strftime("%Y-%m-%d"),
            "action": action,
            "signal_score": int(getattr(row, "signal_score", 0)),
            "execution_date": None,
            "execution_nav": None,
            "trade_fraction": row_trade_fraction,
            "status": "not_executed_no_future_nav",
            "pnl": None,
        }
        if execution_index >= len(nav_values):
            ledger.append(record)
            continue
        execution_date = pd.Timestamp(dates[execution_index])
        price = float(nav_values[execution_index])
        record.update({"execution_date": execution_date.strftime("%Y-%m-%d"), "execution_nav": price})
        if pending_execution_date is not None and signal_date < pending_execution_date:
            record["status"] = "skipped_pending_signal"
            ledger.append(record)
            continue
        pending_execution_date = None
        if action == "sell":
            record["status"] = "skipped_sell_disabled"
        elif cash <= 0:
            record["status"] = "skipped_no_cash"
        else:
            notional = cash * row_trade_fraction
            fee = notional * buy_cost_bps / 10_000.0
            if notional + fee > cash:
                notional = cash / (1.0 + buy_cost_bps / 10_000.0)
                fee = notional * buy_cost_bps / 10_000.0
            bought_shares = notional / price
            shares += bought_shares
            cash -= notional + fee
            pending_execution_date = execution_date
            record.update({"status": "executed", "shares": bought_shares, "fee": fee, "pnl": None})
        ledger.append(record)

    history_rows = []
    executed_by_date: dict[str, list[dict[str, Any]]] = {}
    for trade in ledger:
        if trade["status"] == "executed":
            executed_by_date.setdefault(str(trade["execution_date"]), []).append(trade)
    cash = float(initial_cash)
    shares = 0.0
    for dt, price in zip(prices["date"], prices["unit_nav"]):
        for trade in executed_by_date.get(dt.strftime("%Y-%m-%d"), []):
            notional = float(trade["shares"]) * float(trade["execution_nav"])
            cash -= notional + float(trade.get("fee", 0.0))
            shares += float(trade["shares"])
        value = cash + shares * float(price)
        history_rows.append({
            "date": dt.strftime("%Y-%m-%d"),
            "cash": cash,
            "shares": shares,
            "unit_nav": float(price),
            "portfolio_value": value,
        })
    history = pd.DataFrame(history_rows)
    return {
        "ledger": ledger,
        "portfolio": history,
        "metrics": _metrics(history, ledger, initial_cash),
        "assumptions": {
            "execution_rule": "signal_date_then_first_real_nav_strictly_later",
            "buy_cost_bps": buy_cost_bps,
            "sell_cost_bps": sell_cost_bps,
            "trade_fraction": trade_fraction,
            "signal_budget_column": "trade_fraction" if "trade_fraction" in signal_rows.columns else None,
            "accumulates_existing_position": True,
            "sell_actions_disabled": True,
            "uses_same_day_execution": False,
            "fills_missing_nav": False,
        },
    }


def equal_weight_summary(results: Mapping[str, Mapping[str, Any]], *, initial_cash: float) -> dict[str, Any]:
    """Combine fund histories only on dates observed by every fund."""

    if not results:
        raise ValueError("equal_weight_summary requires at least one fund")
    histories = []
    per_fund_cash = initial_cash / len(results)
    for code, result in sorted(results.items()):
        history = result["portfolio"][["date", "portfolio_value"]].rename(columns={"portfolio_value": code})
        histories.append(history)
    combined = histories[0]
    for history in histories[1:]:
        combined = combined.merge(history, on="date", how="inner", validate="one_to_one")
    code_columns = [code for code in sorted(results)]
    combined["portfolio_value"] = combined[code_columns].sum(axis=1)
    common_start_value = float(combined["portfolio_value"].iloc[0])
    metrics = _metrics(combined[["date", "portfolio_value"]], [], common_start_value)
    metrics["initial_cash"] = initial_cash
    metrics["portfolio_start_value"] = common_start_value
    metrics["trade_count"] = int(sum(result["metrics"].get("trade_count", 0) for result in results.values()))
    metrics["sell_trade_count"] = int(sum(result["metrics"].get("sell_trade_count", 0) for result in results.values()))
    wins = sum(
        float(result["metrics"].get("win_rate") or 0.0) * int(result["metrics"].get("sell_trade_count", 0))
        for result in results.values()
    )
    metrics["win_rate"] = float(wins / metrics["sell_trade_count"]) if metrics["sell_trade_count"] else None
    metrics["common_real_nav_date_count"] = int(len(combined))
    metrics["per_fund_initial_cash"] = per_fund_cash
    return {"portfolio": combined, "metrics": metrics, "assumptions": {"equal_weight": True, "common_real_nav_dates_only": True}}
