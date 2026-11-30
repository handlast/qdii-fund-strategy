"""A small, auditable candidate strategy for daily fund T research.

This module is deliberately only a signal-layer candidate.  It reuses the
unit-NAV indicator calculator and strict next-observed-NAV executors from
``core.pure_indicator``.  It does not create fund OHLCV, trade intraday, or
change the frozen ``pure_indicator_t_v1`` rule.

The rule is fixed, rather than fitted:

* trend confirmation contributes +2 or -2 only when both EMA and MACD agree;
* at least two of ROC12, momentum20, and momentum60 contribute +1 or -1;
* RSI14 or Bollinger Z20 at an extreme contributes a one-point enhancement;
* a ready row buys at score >= 3, sells at score <= -3, and otherwise holds.

The v3 candidate buys 25% of remaining cash on a 60-observation drawdown of
at least 5% combined with an oversold RSI14/Bollinger condition, and never
sells.  The v4 candidate uses the same low-area condition with a MACD
cross-up confirmation, and exits the full position on an overbought condition
with a MACD cross-down confirmation.

The v5 candidate is a gated ensemble: v3 supplies the low-area condition, v4
supplies MACD-confirmed reversal entry and weakening exit, and v1/v2 veto a
new entry when both emit a sell. Its anti-smile-curve guard never averages
down while a position is open, and exits at a 20% trailing-60-observation
drawdown followed by a five-observation re-entry cooldown.

The resulting signals can be passed directly to ``execute_next_real_nav``.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from core.pure_indicator import (
    CORE_INDICATORS,
    _rsi,
    compute_pure_indicators,
    execute_accumulate_next_real_nav,
    execute_next_real_nav,
)


CANDIDATE_STRATEGY_ID = "trend_confirmed_mean_reversion_t_v1"
CANDIDATE_V2_STRATEGY_ID = "trend_confirmed_mean_reversion_t_v2"
CANDIDATE_RULE: dict[str, Any] = {
    "strategy_id": CANDIDATE_STRATEGY_ID,
    "status": "candidate",
    "research_only": True,
    "trend": {
        "bullish": "ema_12 > ema_26 and macd > macd_signal",
        "bearish": "ema_12 < ema_26 and macd < macd_signal",
        "score": {"bullish": 2, "bearish": -2, "mixed": 0},
    },
    "momentum": {
        "fields": ["roc_12", "momentum_20", "momentum_60"],
        "majority": "at least 2 of 3 have the same strict sign",
        "score": {"positive_majority": 1, "negative_majority": -1, "mixed": 0},
    },
    "mean_reversion_enhancement": {
        "oversold": "rsi_14 < 30 or bollinger_z_20 < -1",
        "overbought": "rsi_14 > 70 or bollinger_z_20 > 1",
        "score": {"oversold": 1, "overbought": -1, "neutral": 0},
    },
    "thresholds": {"buy": 3, "sell": -3},
    "warmup": "baseline_ready from pure_indicator (252 usable observations)",
    "execution": "signal_date_then_first_real_nav_strictly_later",
    "kline_proxy_affects_action": False,
}

CANDIDATE_V2_RULE: dict[str, Any] = {
    **CANDIDATE_RULE,
    "strategy_id": CANDIDATE_V2_STRATEGY_ID,
    "incremental_indicators": {
        "rsi_50": "above 50 is +1; below 50 is -1",
        "volatility_20_vs_60": "20-day volatility below 60-day is +1; above is -1",
        "momentum_252": "positive is +1; negative is -1",
    },
    "budget": "optional volatility-scaled buy fraction, capped at 25% of available cash",
}
CANDIDATE_V3_STRATEGY_ID = "dip_accumulation_no_sell_t_v3"
CANDIDATE_V3_RULE: dict[str, Any] = {
    "strategy_id": CANDIDATE_V3_STRATEGY_ID,
    "status": "candidate",
    "research_only": True,
    "warmup": "baseline_ready from pure_indicator (252 usable observations)",
    "dip": {
        "drawdown_60": "unit_nav <= trailing 60-observation high * 0.95",
        "oversold": "rsi_14 <= 35 or bollinger_z_20 <= -1",
        "combined": "drawdown_60 condition AND oversold condition",
    },
    "buy_budget": "25% of remaining cash per trigger",
    "sell_rule": "never sell",
    "execution": "signal_date_then_first_real_nav_strictly_later",
    "kline_proxy_affects_action": False,
}
CANDIDATE_V4_STRATEGY_ID = "dip_reversal_sell_t_v4"
CANDIDATE_V4_RULE: dict[str, Any] = {
    "strategy_id": CANDIDATE_V4_STRATEGY_ID,
    "status": "candidate",
    "research_only": True,
    "warmup": "baseline_ready from pure_indicator (252 usable observations)",
    "entry": {
        "drawdown_60": "drawdown_60 <= -0.05",
        "oversold": "rsi_14 <= 35 or bollinger_z_20 <= -1",
        "reversal_confirmation": (
            "macd > macd_signal and previous macd <= previous macd_signal"
        ),
        "combined": "drawdown_60 AND oversold AND reversal_confirmation",
    },
    "exit": {
        "overbought": "rsi_14 >= 65 or bollinger_z_20 >= 1",
        "weakening_confirmation": (
            "macd < macd_signal and previous macd >= previous macd_signal"
        ),
        "combined": "overbought AND weakening_confirmation",
    },
    "buy_budget": "25% of remaining cash per trigger",
    "sell_rule": "sell full position on exit trigger",
    "execution": "signal_date_then_first_real_nav_strictly_later",
    "kline_proxy_affects_action": False,
}
CANDIDATE_V5_STRATEGY_ID = "ensemble_anti_smile_t_v5"
CANDIDATE_V5_PROTECTIVE_DRAWDOWN = -0.20
CANDIDATE_V5_REENTRY_COOLDOWN = 5
CANDIDATE_V51_STRATEGY_ID = "ensemble_anti_smile_t_v5_1"
CANDIDATE_V51_TREND_BUY_FRACTION = 0.75
CANDIDATE_V51_REBOUND_BUY_FRACTION = 0.50
CANDIDATE_V5_RULE: dict[str, Any] = {
    "strategy_id": CANDIDATE_V5_STRATEGY_ID,
    "status": "candidate",
    "research_only": True,
    "warmup": "baseline_ready from pure_indicator (252 usable observations)",
    "ensemble": {
        "v1_role": "trend/momentum/mean-reversion joint sell veto for new entries",
        "v2_role": "extended trend/momentum joint sell veto for new entries",
        "v3_role": "drawdown_60 <= -0.05 AND oversold condition",
        "v4_role": "reversal-confirmed entry and weakening-confirmed exit",
        "entry": "v4 buy AND NOT (v1 sell AND v2 sell)",
        "exit": "v4 sell OR v1 and v2 both sell OR anti-smile protective exit",
    },
    "anti_smile_curve_guard": {
        "rebound_confirmation": "v4 MACD cross-up on an oversold dip",
        "no_averaging_down": "one position at a time; buy signals are state-gated",
        "protective_drawdown": "drawdown_60 <= -0.20",
        "reentry_cooldown": "5 observed rows after protective exit",
    },
    "buy_budget": "25% of available cash for one entry; no averaging down",
    "sell_rule": "sell full position on ensemble exit or protective exit",
    "execution": "signal_date_then_first_real_nav_strictly_later",
    "kline_proxy_affects_action": False,
}
CANDIDATE_V51_RULE: dict[str, Any] = {
    "strategy_id": CANDIDATE_V51_STRATEGY_ID,
    "parent_strategy_id": CANDIDATE_V5_STRATEGY_ID,
    "status": "candidate",
    "research_only": True,
    "warmup": "baseline_ready from pure_indicator (252 usable observations)",
    "entry": {
        "rebound": "v5 entry candidate",
        "strong_trend": "v1 buy AND v2 buy when flat and not in protective drawdown",
    },
    "exit": "v5 exit unchanged",
    "anti_smile_curve_guard": {
        "no_averaging_down": "one position at a time; buy signals are state-gated",
        "protective_drawdown": "drawdown_60 <= -0.20",
        "reentry_cooldown": "5 observed rows after protective exit",
    },
    "buy_budget": {
        "strong_trend_fraction": CANDIDATE_V51_TREND_BUY_FRACTION,
        "rebound_fraction": CANDIDATE_V51_REBOUND_BUY_FRACTION,
        "no_averaging_down": True,
    },
    "execution": "signal_date_then_first_real_nav_strictly_later",
    "kline_proxy_affects_action": False,
}
CANDIDATE_V41_STRATEGY_ID = "dip_reversal_sell_t_v4_1"
CANDIDATE_V41_RULE: dict[str, Any] = {
    "strategy_id": CANDIDATE_V41_STRATEGY_ID,
    "status": "candidate",
    "research_only": True,
    "parent_strategy": CANDIDATE_V4_STRATEGY_ID,
    "warmup": "baseline_ready from pure_indicator (252 usable observations)",
    "entry": {
        "drawdown_60": "drawdown_60 <= -0.05",
        "oversold": "rsi_14 <= 35 or bollinger_z_20 <= -1",
        "early_reversal_confirmation": (
            "macd_histogram > previous macd_histogram"
        ),
        "combined": "drawdown_60 AND oversold AND early_reversal_confirmation",
    },
    "exit": {
        "overbought": "rsi_14 >= 70 or bollinger_z_20 >= 1.5",
        "weakening_confirmation": (
            "macd_histogram < previous macd_histogram < two_days_prior macd_histogram"
        ),
        "combined": "overbought AND weakening_confirmation",
    },
    "buy_budget": "50% of remaining cash per trigger",
    "sell_rule": "sell full position on exit trigger",
    "execution": "signal_date_then_first_real_nav_strictly_later",
    "kline_proxy_affects_action": False,
}
CANDIDATE_V42_STRATEGY_ID = "dip_reversal_sell_t_v4_2"
CANDIDATE_V42_RULE: dict[str, Any] = {
    "strategy_id": CANDIDATE_V42_STRATEGY_ID,
    "status": "candidate",
    "research_only": True,
    "parent_strategy": CANDIDATE_V41_STRATEGY_ID,
    "warmup": "baseline_ready from pure_indicator (252 usable observations)",
    "confirmation": {
        "candidate_extreme": "candidate is a strict local extreme against the previous 9 observations",
        "confirmation_delay": "three subsequent real NAV observations",
        "minimum_swing": "5% from candidate extreme to confirmation date",
        "lookahead": "none; confirmation only uses observations available on the signal date",
        "minimum_hold": "10 observed NAV rows between entry and exit signals",
        "minimum_reentry_gap": "20 observed NAV rows after an exit before a new entry signal",
    },
    "entry": {
        "drawdown_60_at_candidate": "drawdown_60 <= -0.05",
        "oversold_at_candidate": "rsi_14 <= 35 or bollinger_z_20 <= -1",
        "valley_confirmation": "three consecutive observed NAV increases and rebound >= 5%",
        "combined": "confirmed local valley AND drawdown_60 AND oversold",
    },
    "exit": {
        "overbought_at_candidate": "rsi_14 >= 65 or bollinger_z_20 >= 1",
        "peak_confirmation": "three consecutive observed NAV declines and fall >= 5%",
        "combined": "confirmed local peak AND overbought",
    },
    "buy_budget": "100% of remaining cash per confirmed valley",
    "sell_rule": "sell full position on confirmed peak",
    "execution": "signal_date_then_first_real_nav_strictly_later",
    "kline_proxy_affects_action": False,
}

_MOMENTUM_FIELDS = ("roc_12", "momentum_20", "momentum_60")
_REQUIRED_COLUMNS = {"date", "unit_nav", "baseline_ready", *CORE_INDICATORS}


@dataclass(frozen=True)
class BudgetPolicy:
    """Research-only cash budget policy for one fund sleeve.

    The policy never increases the existing 25% buy budget.  When recent
    annualized volatility is above the target, it reduces the fraction of
    available cash used by a buy signal.  Missing volatility falls back to the
    base fraction rather than inventing a risk estimate.
    """

    base_buy_fraction: float = 0.25
    min_buy_fraction: float = 0.05
    target_annualized_volatility: float = 0.08

    def __post_init__(self) -> None:
        if not 0 < self.min_buy_fraction <= self.base_buy_fraction <= 1:
            raise ValueError("budget fractions must satisfy 0 < min <= base <= 1")
        if self.target_annualized_volatility <= 0:
            raise ValueError("target_annualized_volatility must be positive")

    def buy_fraction_for(self, volatility: object) -> float:
        if pd.isna(volatility):
            return self.base_buy_fraction
        value = float(volatility)
        if not np.isfinite(value) or value <= 0:
            return self.base_buy_fraction
        scaled = self.base_buy_fraction * min(1.0, self.target_annualized_volatility / value)
        return max(self.min_buy_fraction, min(self.base_buy_fraction, scaled))

    def as_dict(self) -> dict[str, Any]:
        return {
            "base_buy_fraction": self.base_buy_fraction,
            "min_buy_fraction": self.min_buy_fraction,
            "target_annualized_volatility": self.target_annualized_volatility,
            "max_buy_fraction": self.base_buy_fraction,
            "research_only": True,
        }


def candidate_rule_manifest() -> dict[str, Any]:
    """Return an independent copy suitable for an audit manifest."""

    return deepcopy(CANDIDATE_RULE)


def _number(value: object) -> float | None:
    if pd.isna(value):
        return None
    result = float(value)
    return result if np.isfinite(result) else None


def _majority_score(row: Any) -> int:
    values = [_number(getattr(row, field)) for field in _MOMENTUM_FIELDS]
    positive = sum(value is not None and value > 0 for value in values)
    negative = sum(value is not None and value < 0 for value in values)
    if positive >= 2:
        return 1
    if negative >= 2:
        return -1
    return 0


def generate_candidate_signals(indicators: pd.DataFrame) -> pd.DataFrame:
    """Generate fixed candidate signals from already-computed indicators."""

    missing = _REQUIRED_COLUMNS - set(indicators.columns)
    if missing:
        raise ValueError(f"candidate signals: missing indicator columns {sorted(missing)}")

    out = indicators[["date", "unit_nav", "baseline_ready"]].copy()
    rows: list[dict[str, object]] = []
    for row in indicators.itertuples(index=False):
        ema12 = _number(getattr(row, "ema_12"))
        ema26 = _number(getattr(row, "ema_26"))
        macd = _number(getattr(row, "macd"))
        macd_signal = _number(getattr(row, "macd_signal"))
        bullish = (
            ema12 is not None
            and ema26 is not None
            and macd is not None
            and macd_signal is not None
            and ema12 > ema26
            and macd > macd_signal
        )
        bearish = (
            ema12 is not None
            and ema26 is not None
            and macd is not None
            and macd_signal is not None
            and ema12 < ema26
            and macd < macd_signal
        )
        trend_score = 2 if bullish else -2 if bearish else 0
        momentum_score = _majority_score(row)

        rsi = _number(getattr(row, "rsi_14"))
        bollinger_z = _number(getattr(row, "bollinger_z_20"))
        oversold = (rsi is not None and rsi < 30) or (
            bollinger_z is not None and bollinger_z < -1
        )
        overbought = (rsi is not None and rsi > 70) or (
            bollinger_z is not None and bollinger_z > 1
        )
        mean_reversion_score = 1 if oversold else -1 if overbought else 0
        score = trend_score + momentum_score + mean_reversion_score

        baseline_ready = bool(getattr(row, "baseline_ready"))
        if not baseline_ready:
            action, status = "hold", "warmup"
        elif score >= 3:
            action, status = "buy", "ready"
        elif score <= -3:
            action, status = "sell", "ready"
        else:
            action, status = "hold", "ready"

        rows.append(
            {
                "trend_score": trend_score,
                "momentum_score": momentum_score,
                "mean_reversion_score": mean_reversion_score,
                "trend_state": "bullish" if bullish else "bearish" if bearish else "mixed",
                "momentum_state": (
                    "positive_majority"
                    if momentum_score > 0
                    else "negative_majority"
                    if momentum_score < 0
                    else "mixed"
                ),
                "oversold": bool(oversold),
                "overbought": bool(overbought),
                "signal_score": score,
                "action": action,
                "signal_status": status,
            }
        )

    out = pd.concat([out, pd.DataFrame(rows, index=out.index)], axis=1)
    out.attrs.update(indicators.attrs)
    out.attrs["strategy_id"] = CANDIDATE_STRATEGY_ID
    out.attrs["strategy_rule"] = candidate_rule_manifest()
    return out


def generate_candidate_v2_signals(
    indicators: pd.DataFrame,
    *,
    budget_policy: BudgetPolicy | None = None,
) -> pd.DataFrame:
    """Generate v2 signals and optional volatility-scaled buy budgets."""

    base = generate_candidate_signals(indicators)
    dates = pd.to_datetime(indicators["date"], errors="coerce").dt.normalize()
    quality = indicators.attrs.get("quality") or {}
    usable_start = pd.Timestamp(quality.get("usable_start", dates.iloc[0]))
    price = pd.to_numeric(indicators["unit_nav"], errors="coerce").where(dates >= usable_start)
    rsi50 = _rsi(price, 50)
    momentum252 = price / price.shift(252) - 1.0
    components = pd.DataFrame(
        {
            "rsi50_score": np.select([rsi50 > 50, rsi50 < 50], [1, -1], default=0),
            "volatility_score": np.select(
                [
                    indicators["volatility_20"] < indicators["volatility_60"],
                    indicators["volatility_20"] > indicators["volatility_60"],
                ],
                [1, -1],
                default=0,
            ),
            "momentum252_score": np.select(
                [momentum252 > 0, momentum252 < 0], [1, -1], default=0
            ),
        },
        index=indicators.index,
    )
    components.loc[~indicators["baseline_ready"], :] = 0
    extra_score = components.sum(axis=1)
    out = base.copy()
    out = pd.concat([out, components], axis=1)
    out["v2_extra_score"] = extra_score
    out["signal_score"] = out["signal_score"] + extra_score
    ready = out["baseline_ready"].astype(bool)
    out["action"] = np.where(
        ready & (out["signal_score"] >= 3),
        "buy",
        np.where(ready & (out["signal_score"] <= -3), "sell", "hold"),
    )
    out.loc[~ready, "signal_status"] = "warmup"
    if budget_policy is not None:
        out["trade_fraction"] = indicators["volatility_20"].map(
            budget_policy.buy_fraction_for
        )
    out.attrs["strategy_id"] = CANDIDATE_V2_STRATEGY_ID
    out.attrs["strategy_rule"] = deepcopy(CANDIDATE_V2_RULE)
    if budget_policy is not None:
        out.attrs["strategy_rule"]["budget_policy"] = budget_policy.as_dict()
    return out


def generate_candidate_v3_signals(indicators: pd.DataFrame) -> pd.DataFrame:
    """Generate fixed dip-accumulation signals with no sell actions."""

    required = {"date", "unit_nav", "baseline_ready", "rsi_14", "bollinger_z_20", "drawdown_60"}
    missing = required - set(indicators.columns)
    if missing:
        raise ValueError(f"v3 signals: missing indicator columns {sorted(missing)}")

    out = indicators[["date", "unit_nav", "baseline_ready"]].copy()
    ready = indicators["baseline_ready"].astype(bool)
    drawdown = pd.to_numeric(indicators["drawdown_60"], errors="coerce")
    rsi = pd.to_numeric(indicators["rsi_14"], errors="coerce")
    bollinger_z = pd.to_numeric(indicators["bollinger_z_20"], errors="coerce")
    drawdown_trigger = drawdown <= -0.05
    oversold_trigger = (rsi <= 35.0) | (bollinger_z <= -1.0)
    dip_signal = ready & drawdown_trigger & oversold_trigger
    out["drawdown_60_trigger"] = drawdown_trigger.fillna(False)
    out["oversold_trigger"] = oversold_trigger.fillna(False)
    out["dip_signal"] = dip_signal
    out["signal_score"] = dip_signal.astype(int)
    out["action"] = np.where(dip_signal, "buy", "hold")
    out["signal_status"] = np.where(ready, "ready", "warmup")
    out["trade_fraction"] = 0.25
    out.attrs.update(indicators.attrs)
    out.attrs["strategy_id"] = CANDIDATE_V3_STRATEGY_ID
    out.attrs["strategy_rule"] = deepcopy(CANDIDATE_V3_RULE)
    return out


def generate_candidate_v4_signals(indicators: pd.DataFrame) -> pd.DataFrame:
    """Generate fixed dip-entry and rebound-exit signals with no lookahead."""

    required = {
        "date",
        "unit_nav",
        "baseline_ready",
        "drawdown_60",
        "rsi_14",
        "bollinger_z_20",
        "macd",
        "macd_signal",
    }
    missing = required - set(indicators.columns)
    if missing:
        raise ValueError(f"v4 signals: missing indicator columns {sorted(missing)}")

    out = indicators[["date", "unit_nav", "baseline_ready"]].copy()
    ready = indicators["baseline_ready"].astype(bool)
    drawdown = pd.to_numeric(indicators["drawdown_60"], errors="coerce")
    rsi = pd.to_numeric(indicators["rsi_14"], errors="coerce")
    bollinger_z = pd.to_numeric(indicators["bollinger_z_20"], errors="coerce")
    macd = pd.to_numeric(indicators["macd"], errors="coerce")
    macd_signal = pd.to_numeric(indicators["macd_signal"], errors="coerce")
    previous_macd = macd.shift(1)
    previous_macd_signal = macd_signal.shift(1)

    drawdown_trigger = drawdown <= -0.05
    oversold_trigger = (rsi <= 35.0) | (bollinger_z <= -1.0)
    overbought_trigger = (rsi >= 65.0) | (bollinger_z >= 1.0)
    reversal_up = (macd > macd_signal) & (previous_macd <= previous_macd_signal)
    reversal_down = (macd < macd_signal) & (previous_macd >= previous_macd_signal)
    buy_signal = ready & drawdown_trigger & oversold_trigger & reversal_up
    sell_signal = ready & overbought_trigger & reversal_down

    out["drawdown_60_trigger"] = drawdown_trigger.fillna(False)
    out["oversold_trigger"] = oversold_trigger.fillna(False)
    out["overbought_trigger"] = overbought_trigger.fillna(False)
    out["reversal_up_confirmation"] = reversal_up.fillna(False)
    out["reversal_down_confirmation"] = reversal_down.fillna(False)
    out["signal_score"] = np.select([buy_signal, sell_signal], [1, -1], default=0)
    out["action"] = np.select([buy_signal, sell_signal], ["buy", "sell"], default="hold")
    out["signal_status"] = np.where(ready, "ready", "warmup")
    out["trade_fraction"] = 0.25
    out.attrs.update(indicators.attrs)
    out.attrs["strategy_id"] = CANDIDATE_V4_STRATEGY_ID
    out.attrs["strategy_rule"] = deepcopy(CANDIDATE_V4_RULE)
    return out


def generate_candidate_v5_signals(indicators: pd.DataFrame) -> pd.DataFrame:
    """Generate the fixed v1-v4 ensemble with an anti-smile guard."""

    required = {"date", "unit_nav", "baseline_ready", "drawdown_60"}
    missing = required - set(indicators.columns)
    if missing:
        raise ValueError(f"v5 signals: missing indicator columns {sorted(missing)}")

    v1 = generate_candidate_signals(indicators)
    v2 = generate_candidate_v2_signals(indicators)
    v3 = generate_candidate_v3_signals(indicators)
    v4 = generate_candidate_v4_signals(indicators)
    out = indicators[["date", "unit_nav", "baseline_ready"]].copy()

    ready = indicators["baseline_ready"].astype(bool).fillna(False)
    drawdown = pd.to_numeric(indicators["drawdown_60"], errors="coerce")
    v1_sell = v1["action"].eq("sell")
    v2_sell = v2["action"].eq("sell")
    v3_dip = v3["dip_signal"].astype(bool)
    v4_entry = v4["action"].eq("buy")
    v4_exit = v4["action"].eq("sell")
    rebound_confirmation = v4["reversal_up_confirmation"].astype(bool)
    joint_sell_veto = v1_sell & v2_sell
    protective_exit = (drawdown <= CANDIDATE_V5_PROTECTIVE_DRAWDOWN).fillna(False)
    entry_candidate = (
        ready
        & v3_dip
        & v4_entry
        & ~joint_sell_veto
        & rebound_confirmation
        & ~protective_exit
    )
    ensemble_exit = v4_exit | joint_sell_veto | protective_exit

    actions: list[str] = []
    statuses: list[str] = []
    position_after_signal: list[bool] = []
    cooldown_rows: list[int] = []
    in_position = False
    cooldown = 0
    for i, is_ready in enumerate(ready.to_numpy(dtype=bool)):
        if not is_ready:
            action, status = "hold", "warmup"
        else:
            if cooldown > 0:
                cooldown -= 1
            if in_position:
                if bool(ensemble_exit.iloc[i]):
                    action, status = "sell", "ready"
                    in_position = False
                    if bool(protective_exit.iloc[i]):
                        cooldown = CANDIDATE_V5_REENTRY_COOLDOWN
                else:
                    action, status = "hold", "ready"
            elif cooldown > 0:
                action, status = "hold", "cooldown"
            elif bool(entry_candidate.iloc[i]):
                action, status = "buy", "ready"
                in_position = True
            else:
                action, status = "hold", "ready"
        actions.append(action)
        statuses.append(status)
        position_after_signal.append(in_position)
        cooldown_rows.append(cooldown)

    ensemble_score = (
        pd.to_numeric(v1["signal_score"], errors="coerce").fillna(0)
        + pd.to_numeric(v2["signal_score"], errors="coerce").fillna(0)
        + v3_dip.astype(int)
        + np.where(v4_entry, 2, np.where(v4_exit, -2, 0))
    ).astype(int)
    out["v1_action"] = v1["action"].astype(str)
    out["v2_action"] = v2["action"].astype(str)
    out["v3_dip_signal"] = v3_dip
    out["v4_entry_signal"] = v4_entry
    out["v4_exit_signal"] = v4_exit
    out["rebound_confirmation"] = rebound_confirmation
    out["anti_smile_protective_exit"] = protective_exit
    out["entry_candidate"] = entry_candidate
    out["ensemble_exit_trigger"] = ensemble_exit
    out["cooldown_observations_remaining"] = cooldown_rows
    out["in_position_after_signal"] = position_after_signal
    out["signal_score"] = ensemble_score
    out["action"] = actions
    out["signal_status"] = statuses
    out["trade_fraction"] = 0.25
    out.attrs.update(indicators.attrs)
    out.attrs["strategy_id"] = CANDIDATE_V5_STRATEGY_ID
    out.attrs["strategy_rule"] = deepcopy(CANDIDATE_V5_RULE)
    return out


def generate_candidate_v51_signals(indicators: pd.DataFrame) -> pd.DataFrame:
    """Generate v5 with strong-trend entries and larger state-gated budgets."""

    base = generate_candidate_v5_signals(indicators)
    out = base.copy()
    ready = base["baseline_ready"].astype(bool).fillna(False)
    protective_exit = base["anti_smile_protective_exit"].astype(bool)
    rebound_entry = base["entry_candidate"].astype(bool)
    strong_trend_entry = (
        ready
        & base["v1_action"].eq("buy")
        & base["v2_action"].eq("buy")
        & ~protective_exit
    )
    entry_candidate = rebound_entry | strong_trend_entry
    ensemble_exit = base["ensemble_exit_trigger"].astype(bool)

    actions: list[str] = []
    statuses: list[str] = []
    position_after_signal: list[bool] = []
    cooldown_rows: list[int] = []
    in_position = False
    cooldown = 0
    for i, is_ready in enumerate(ready.to_numpy(dtype=bool)):
        if not is_ready:
            action, status = "hold", "warmup"
        else:
            if cooldown > 0:
                cooldown -= 1
            if in_position:
                if bool(ensemble_exit.iloc[i]):
                    action, status = "sell", "ready"
                    in_position = False
                    if bool(protective_exit.iloc[i]):
                        cooldown = CANDIDATE_V5_REENTRY_COOLDOWN
                else:
                    action, status = "hold", "ready"
            elif cooldown > 0:
                action, status = "hold", "cooldown"
            elif bool(entry_candidate.iloc[i]):
                action, status = "buy", "ready"
                in_position = True
            else:
                action, status = "hold", "ready"
        actions.append(action)
        statuses.append(status)
        position_after_signal.append(in_position)
        cooldown_rows.append(cooldown)

    out["rebound_entry_candidate"] = rebound_entry
    out["strong_trend_entry_candidate"] = strong_trend_entry
    out["entry_candidate"] = entry_candidate
    out["cooldown_observations_remaining"] = cooldown_rows
    out["in_position_after_signal"] = position_after_signal
    out["action"] = actions
    out["signal_status"] = statuses
    out["trade_fraction"] = np.where(
        strong_trend_entry,
        CANDIDATE_V51_TREND_BUY_FRACTION,
        np.where(rebound_entry, CANDIDATE_V51_REBOUND_BUY_FRACTION, 0.0),
    )
    out.attrs.update(indicators.attrs)
    out.attrs["strategy_id"] = CANDIDATE_V51_STRATEGY_ID
    out.attrs["strategy_rule"] = deepcopy(CANDIDATE_V51_RULE)
    return out


def generate_candidate_v41_signals(indicators: pd.DataFrame) -> pd.DataFrame:
    """Generate an earlier-entry, trend-preserving v4.1 candidate."""

    required = {
        "date",
        "unit_nav",
        "baseline_ready",
        "drawdown_60",
        "rsi_14",
        "bollinger_z_20",
        "macd",
        "macd_signal",
    }
    missing = required - set(indicators.columns)
    if missing:
        raise ValueError(f"v4.1 signals: missing indicator columns {sorted(missing)}")

    out = indicators[["date", "unit_nav", "baseline_ready"]].copy()
    ready = indicators["baseline_ready"].astype(bool)
    drawdown = pd.to_numeric(indicators["drawdown_60"], errors="coerce")
    rsi = pd.to_numeric(indicators["rsi_14"], errors="coerce")
    bollinger_z = pd.to_numeric(indicators["bollinger_z_20"], errors="coerce")
    macd = pd.to_numeric(indicators["macd"], errors="coerce")
    macd_signal = pd.to_numeric(indicators["macd_signal"], errors="coerce")
    histogram = macd - macd_signal
    previous_histogram = histogram.shift(1)
    two_days_prior_histogram = histogram.shift(2)

    drawdown_trigger = drawdown <= -0.05
    oversold_trigger = (rsi <= 35.0) | (bollinger_z <= -1.0)
    overbought_trigger = (rsi >= 70.0) | (bollinger_z >= 1.5)
    reversal_up = histogram > previous_histogram
    reversal_down = (histogram < previous_histogram) & (
        previous_histogram < two_days_prior_histogram
    )
    buy_signal = ready & drawdown_trigger & oversold_trigger & reversal_up
    sell_signal = ready & overbought_trigger & reversal_down

    out["drawdown_60_trigger"] = drawdown_trigger.fillna(False)
    out["oversold_trigger"] = oversold_trigger.fillna(False)
    out["overbought_trigger"] = overbought_trigger.fillna(False)
    out["macd_histogram"] = histogram
    out["histogram_improving"] = reversal_up.fillna(False)
    out["histogram_weakening_two_days"] = reversal_down.fillna(False)
    out["signal_score"] = np.select([buy_signal, sell_signal], [1, -1], default=0)
    out["action"] = np.select([buy_signal, sell_signal], ["buy", "sell"], default="hold")
    out["signal_status"] = np.where(ready, "ready", "warmup")
    out["trade_fraction"] = 0.50
    out.attrs.update(indicators.attrs)
    out.attrs["strategy_id"] = CANDIDATE_V41_STRATEGY_ID
    out.attrs["strategy_rule"] = deepcopy(CANDIDATE_V41_RULE)
    return out


def generate_candidate_v42_signals(indicators: pd.DataFrame) -> pd.DataFrame:
    """Generate low-frequency confirmed swing-valley and swing-peak signals."""

    required = {
        "date",
        "unit_nav",
        "baseline_ready",
        "drawdown_60",
        "rsi_14",
        "bollinger_z_20",
    }
    missing = required - set(indicators.columns)
    if missing:
        raise ValueError(f"v4.2 signals: missing indicator columns {sorted(missing)}")

    out = indicators[["date", "unit_nav", "baseline_ready"]].copy()
    ready = indicators["baseline_ready"].astype(bool)
    price = pd.to_numeric(indicators["unit_nav"], errors="coerce")
    drawdown = pd.to_numeric(indicators["drawdown_60"], errors="coerce")
    rsi = pd.to_numeric(indicators["rsi_14"], errors="coerce")
    bollinger_z = pd.to_numeric(indicators["bollinger_z_20"], errors="coerce")

    # At signal date t, t-3 is the candidate extreme.  The three observations
    # t-2, t-1, and t are therefore confirmation data already available at t.
    candidate_price = price.shift(3)
    prior_prices = pd.concat(
        [price.shift(offset) for offset in range(4, 13)], axis=1
    )
    local_valley = candidate_price < prior_prices.min(axis=1)
    local_peak = candidate_price > prior_prices.max(axis=1)
    first_after = price.shift(2)
    second_after = price.shift(1)
    third_after = price
    rebound_pct = third_after / candidate_price - 1.0
    fall_pct = candidate_price / third_after - 1.0
    three_rises = (
        (first_after > candidate_price)
        & (second_after > first_after)
        & (third_after > second_after)
    )
    three_falls = (
        (first_after < candidate_price)
        & (second_after < first_after)
        & (third_after < second_after)
    )
    valley_rebound = three_rises & (rebound_pct >= 0.05)
    peak_fall = three_falls & (fall_pct >= 0.05)
    valley_drawdown = drawdown.shift(3) <= -0.05
    valley_oversold = (rsi.shift(3) <= 35.0) | (bollinger_z.shift(3) <= -1.0)
    peak_overbought = (rsi.shift(3) >= 65.0) | (bollinger_z.shift(3) >= 1.0)
    raw_buy_signal = local_valley & valley_drawdown & valley_oversold & valley_rebound
    raw_sell_signal = local_peak & peak_overbought & peak_fall

    # Keep the signal stream low frequency and aligned with the single-position
    # executor: a new entry is accepted only when flat, and a new exit only
    # after the minimum observed holding interval.
    accepted_actions = np.full(len(out), "hold", dtype=object)
    position_open = False
    last_trade_index: int | None = None
    for index, (ready_now, buy_now, sell_now) in enumerate(
        zip(
            ready.to_numpy(dtype=bool),
            raw_buy_signal.fillna(False).to_numpy(dtype=bool),
            raw_sell_signal.fillna(False).to_numpy(dtype=bool),
        )
    ):
        if not ready_now:
            continue
        elapsed = index - last_trade_index if last_trade_index is not None else None
        if position_open:
            if sell_now and (elapsed is None or elapsed >= 10):
                accepted_actions[index] = "sell"
                position_open = False
                last_trade_index = index
        elif buy_now and (elapsed is None or elapsed >= 20):
            accepted_actions[index] = "buy"
            position_open = True
            last_trade_index = index
    buy_signal = pd.Series(accepted_actions == "buy", index=out.index)
    sell_signal = pd.Series(accepted_actions == "sell", index=out.index)

    out["candidate_valley"] = local_valley.fillna(False)
    out["candidate_peak"] = local_peak.fillna(False)
    out["valley_rebound_pct"] = rebound_pct
    out["peak_fall_pct"] = fall_pct
    out["confirmed_valley"] = buy_signal
    out["confirmed_peak"] = sell_signal
    out["signal_score"] = np.select([buy_signal, sell_signal], [1, -1], default=0)
    out["action"] = np.select([buy_signal, sell_signal], ["buy", "sell"], default="hold")
    out["signal_status"] = np.where(ready, "ready", "warmup")
    out["trade_fraction"] = 1.0
    out.attrs.update(indicators.attrs)
    out.attrs["strategy_id"] = CANDIDATE_V42_STRATEGY_ID
    out.attrs["strategy_rule"] = deepcopy(CANDIDATE_V42_RULE)
    return out


def run_candidate_t(
    nav: pd.DataFrame,
    *,
    strategy: str = "v1",
    budget_policy: BudgetPolicy | None = None,
    initial_cash: float = 100_000.0,
    buy_cost_bps: float = 0.0,
    sell_cost_bps: float = 0.0,
    trade_fraction: float = 0.25,
) -> dict[str, Any]:
    """Compute candidate signals and execute them under the fixed NAV contract."""

    indicators = compute_pure_indicators(nav)
    if strategy == "v1":
        if budget_policy is not None:
            raise ValueError("budget_policy is only supported by strategy='v2'")
        signals = generate_candidate_signals(indicators)
        strategy_id = CANDIDATE_STRATEGY_ID
        strategy_rule = deepcopy(CANDIDATE_RULE)
    elif strategy == "v2":
        signals = generate_candidate_v2_signals(indicators, budget_policy=budget_policy)
        strategy_id = CANDIDATE_V2_STRATEGY_ID
        strategy_rule = deepcopy(CANDIDATE_V2_RULE)
        if budget_policy is not None:
            strategy_rule["budget_policy"] = budget_policy.as_dict()
    elif strategy == "v3":
        if budget_policy is not None:
            raise ValueError("budget_policy is only supported by strategy='v2'")
        signals = generate_candidate_v3_signals(indicators)
        strategy_id = CANDIDATE_V3_STRATEGY_ID
        strategy_rule = deepcopy(CANDIDATE_V3_RULE)
    elif strategy == "v4":
        if budget_policy is not None:
            raise ValueError("budget_policy is only supported by strategy='v2'")
        signals = generate_candidate_v4_signals(indicators)
        strategy_id = CANDIDATE_V4_STRATEGY_ID
        strategy_rule = deepcopy(CANDIDATE_V4_RULE)
    elif strategy == "v5":
        if budget_policy is not None:
            raise ValueError("budget_policy is only supported by strategy='v2'")
        signals = generate_candidate_v5_signals(indicators)
        strategy_id = CANDIDATE_V5_STRATEGY_ID
        strategy_rule = deepcopy(CANDIDATE_V5_RULE)
    elif strategy == "v5.1":
        if budget_policy is not None:
            raise ValueError("budget_policy is only supported by strategy='v2'")
        signals = generate_candidate_v51_signals(indicators)
        strategy_id = CANDIDATE_V51_STRATEGY_ID
        strategy_rule = deepcopy(CANDIDATE_V51_RULE)
    elif strategy == "v4.1":
        if budget_policy is not None:
            raise ValueError("budget_policy is only supported by strategy='v2'")
        signals = generate_candidate_v41_signals(indicators)
        strategy_id = CANDIDATE_V41_STRATEGY_ID
        strategy_rule = deepcopy(CANDIDATE_V41_RULE)
    elif strategy == "v4.2":
        if budget_policy is not None:
            raise ValueError("budget_policy is only supported by strategy='v2'")
        signals = generate_candidate_v42_signals(indicators)
        strategy_id = CANDIDATE_V42_STRATEGY_ID
        strategy_rule = deepcopy(CANDIDATE_V42_RULE)
    else:
        raise ValueError(
            "strategy must be 'v1', 'v2', 'v3', 'v4', 'v5', 'v5.1', 'v4.1', or 'v4.2'"
        )
    executor = execute_accumulate_next_real_nav if strategy == "v3" else execute_next_real_nav
    result = executor(
        nav,
        signals,
        initial_cash=initial_cash,
        buy_cost_bps=buy_cost_bps,
        sell_cost_bps=sell_cost_bps,
        trade_fraction=trade_fraction,
    )
    result["strategy_id"] = strategy_id
    result["indicators"] = indicators
    result["signals"] = signals
    result["strategy_rule"] = strategy_rule
    result["assumptions"] = {
        **result["assumptions"],
        "strategy_id": strategy_id,
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
    }
    return result
