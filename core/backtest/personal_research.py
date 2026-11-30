"""Shared contract and lot replay for the personal short-holding model.

This module deliberately stays separate from the legacy DCA accounting.  The
legacy path remains available for existing reports; callers opt into this
contract when they need an auditable, short-holding personal research result.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
import json
import math

import numpy as np
import pandas as pd

from core.backtest.replay import InputManifestMismatch
from core.backtest.contract import (
    BACKTEST_CREDIBILITY_BLOCKED,
    input_manifest_sha256_for_nav,
    research_contract_fields,
)


PERSONAL_RESEARCH_RETURN_BASIS = "unit_nav_unadjusted_research_only"
UNIT_NAV_BASIS_ALIASES = frozenset(
    {
        "unit_nav",
        "nav",
        "unit_nav_unadjusted",
        PERSONAL_RESEARCH_RETURN_BASIS,
    }
)
REJECTED_NAV_BASES = frozenset(
    {
        "acc_nav",
        "acc_nav_research_only",
        "adjusted_nav",
        "adjusted_nav_research_candidate",
    }
)
NET_RETURN_BLOCKED_MISSING_FEE = "blocked_missing_fee_schedule"
NET_RETURN_DATA_INSUFFICIENT = "data_insufficient_missing_sell_nav"
NET_RETURN_OK = "ok"


class PersonalResearchContractError(ValueError):
    """Raised when personal research inputs violate the fixed contract."""


def _finite_float(value: object, label: str) -> float:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise PersonalResearchContractError(f"{label} must be finite") from exc
    if not math.isfinite(number):
        raise PersonalResearchContractError(f"{label} must be finite")
    return number


def _canonical_basis(value: object) -> str:
    return str(value or "").strip().lower()


@dataclass(frozen=True)
class PersonalResearchContract:
    """Fixed semantics for the personal short-holding research profile."""

    return_basis: str = PERSONAL_RESEARCH_RETURN_BASIS
    dividend_policy: str = "excluded_price_return"
    max_holding_days: int = 31
    execution_policy: str = "next_available_nav"
    missing_availability_policy: str = "next_observation_assumption"
    missing_fee_policy: str = "gross_only_net_blocked"
    research_only: bool = True

    def __post_init__(self) -> None:
        if self.return_basis != PERSONAL_RESEARCH_RETURN_BASIS:
            raise PersonalResearchContractError(
                "personal research requires unit_nav_unadjusted_research_only"
            )
        if self.dividend_policy != "excluded_price_return":
            raise PersonalResearchContractError("personal research excludes dividends")
        if int(self.max_holding_days) != self.max_holding_days or self.max_holding_days < 1:
            raise PersonalResearchContractError("max_holding_days must be a positive integer")
        if self.execution_policy != "next_available_nav":
            raise PersonalResearchContractError("execution policy must be next_available_nav")
        if self.missing_availability_policy != "next_observation_assumption":
            raise PersonalResearchContractError(
                "missing availability policy must be next_observation_assumption"
            )
        if self.missing_fee_policy != "gross_only_net_blocked":
            raise PersonalResearchContractError(
                "missing fee policy must be gross_only_net_blocked"
            )
        if self.research_only is not True:
            raise PersonalResearchContractError("personal research must remain research_only")

    def to_dict(self) -> dict[str, object]:
        return {
            "return_basis": self.return_basis,
            "dividend_policy": self.dividend_policy,
            "max_holding_days": int(self.max_holding_days),
            "execution_policy": self.execution_policy,
            "missing_availability_policy": self.missing_availability_policy,
            "missing_fee_policy": self.missing_fee_policy,
            "research_only": True,
        }

    def validate_frame(
        self,
        frame: pd.DataFrame,
        *,
        require_score: bool = False,
    ) -> pd.DataFrame:
        """Validate and normalize a daily unit-NAV frame.

        A frame containing both a unit NAV and an accumulated/adjusted NAV is
        intentionally rejected.  Select the unit column before entering this
        contract rather than relying on an implicit fallback.
        """
        if not isinstance(frame, pd.DataFrame) or frame.empty:
            raise PersonalResearchContractError("personal research NAV input is empty")
        if "date" not in frame.columns:
            raise PersonalResearchContractError("personal research input requires date")
        if require_score and "score" not in frame.columns:
            raise PersonalResearchContractError("personal research input requires score")

        attrs = frame.attrs if isinstance(frame.attrs, dict) else {}
        columns = {str(column) for column in frame.columns}
        if "unit_nav" not in columns and "nav" not in columns:
            raise PersonalResearchContractError("personal research input requires explicit unit_nav")

        basis_metadata = [
            _canonical_basis(attrs.get(key))
            for key in ("return_basis", "nav_basis", "execution_nav_basis")
            if _canonical_basis(attrs.get(key))
        ]
        if not basis_metadata:
            raise PersonalResearchContractError(
                "personal research NAV basis metadata is required"
            )
        basis_categories = {
            "unit_nav" if value in UNIT_NAV_BASIS_ALIASES else value
            for value in basis_metadata
        }
        if len(basis_categories) > 1:
            raise PersonalResearchContractError(
                "personal research NAV basis metadata is mixed"
            )
        explicit_basis = basis_metadata[0]
        if explicit_basis in REJECTED_NAV_BASES:
            raise PersonalResearchContractError(
                f"personal research cannot use {explicit_basis} as execution basis"
            )
        if "unit_nav" in columns:
            nav_column = "unit_nav"
            if explicit_basis and explicit_basis not in UNIT_NAV_BASIS_ALIASES:
                raise PersonalResearchContractError("personal research NAV basis is not unit_nav")
        else:
            nav_column = "nav"
            if explicit_basis not in UNIT_NAV_BASIS_ALIASES:
                raise PersonalResearchContractError(
                    "NAV basis metadata must explicitly identify unit_nav"
                )

        mixed_columns = columns.intersection({"acc_nav", "adjusted_nav"})
        if mixed_columns:
            raise PersonalResearchContractError(
                f"mixed NAV basis is not allowed: {sorted(mixed_columns)}"
            )

        out = frame.copy()
        dates = pd.to_datetime(out["date"], errors="coerce")
        if dates.isna().any():
            raise PersonalResearchContractError("personal research dates must be parseable")
        normalized_dates = dates.dt.normalize()
        if normalized_dates.duplicated().any() or not normalized_dates.is_monotonic_increasing:
            raise PersonalResearchContractError(
                "personal research dates must be strictly increasing and unique"
            )
        out["date"] = normalized_dates
        values = pd.to_numeric(out[nav_column], errors="coerce").to_numpy(dtype=float)
        if not np.isfinite(values).all() or not (values > 0).all():
            raise PersonalResearchContractError("personal research unit_nav must be finite and > 0")
        if nav_column != "unit_nav":
            out["unit_nav"] = values

        for column in ("available_at", "available_date", "publication_at", "publication_date"):
            if column not in out.columns:
                continue
            parsed = pd.to_datetime(out[column], errors="coerce")
            if parsed.isna().any():
                raise PersonalResearchContractError(
                    f"{column} must be parseable when supplied"
                )
            out[column] = parsed

        out.attrs = dict(attrs)
        out.attrs["return_basis"] = PERSONAL_RESEARCH_RETURN_BASIS
        out.attrs["nav_basis"] = "unit_nav"
        out.attrs["dividend_policy"] = self.dividend_policy
        out.attrs["timing_assumption"] = self.timing_assumption(out)
        out.attrs["research_only"] = True
        out.attrs["production_allowed"] = False
        return out

    def validate_series(self, series: pd.Series, *, code: str = "NAV") -> pd.DataFrame:
        if not isinstance(series, pd.Series):
            raise PersonalResearchContractError(f"{code}: NAV must be a Series")
        attrs = series.attrs if isinstance(series.attrs, dict) else {}
        if not attrs.get("return_basis") and not attrs.get("nav_basis"):
            raise PersonalResearchContractError(f"{code}: unit_nav basis metadata is missing")
        frame = pd.DataFrame({"date": pd.to_datetime(series.index), "unit_nav": series.to_numpy()})
        frame.attrs = dict(attrs)
        return self.validate_frame(frame)

    @staticmethod
    def timing_assumption(frame: pd.DataFrame) -> str:
        if any(
            column in frame.columns
            for column in ("available_at", "available_date", "publication_at", "publication_date")
        ):
            return "available_timestamp"
        return "next_observation_assumption"

    def next_available_observation(
        self,
        frame: pd.DataFrame,
        signal_date: object,
    ) -> pd.Series | None:
        """Return the first NAV strictly after a signal date."""
        validated = self.validate_frame(frame)
        signal = pd.Timestamp(signal_date).normalize()
        availability_column = next(
            (
                column
                for column in (
                    "available_at",
                    "available_date",
                    "publication_at",
                    "publication_date",
                )
                if column in validated.columns
            ),
            None,
        )
        for index, row in validated.iterrows():
            observation_date = pd.Timestamp(row["date"])
            if observation_date <= signal:
                continue
            if availability_column is not None:
                try:
                    if pd.Timestamp(row[availability_column]).normalize() > observation_date:
                        continue
                except (TypeError, ValueError):
                    continue
            return row
        return None


DEFAULT_PERSONAL_RESEARCH_CONTRACT = PersonalResearchContract()


@dataclass(frozen=True)
class FeeBand:
    """Redemption rate selected by the lot's calendar holding days."""

    max_holding_days: int | None
    rate: float

    def __post_init__(self) -> None:
        if self.max_holding_days is not None and (
            int(self.max_holding_days) != self.max_holding_days or self.max_holding_days < 1
        ):
            raise PersonalResearchContractError("fee band max_holding_days must be positive")
        rate = _finite_float(self.rate, "fee rate")
        if rate < 0:
            raise PersonalResearchContractError("fee rate must be non-negative")
        object.__setattr__(self, "rate", rate)

    def to_dict(self) -> dict[str, object]:
        return {
            "max_holding_days": self.max_holding_days,
            "rate": self.rate,
        }


@dataclass(frozen=True)
class FeeSchedule:
    """Explicit subscription and redemption fee schedule.

    ``redemption_rates`` accepts ``{max_holding_days: rate}``; ``None`` is the
    open-ended final band.  A scalar ``redemption_rate`` is an explicit
    open-ended schedule, not a hidden default.
    """

    buy_rate: float | None = None
    buy_fee_rate: float | None = None
    subscribe_rate: float | None = None
    redemption_rate: float | None = None
    redemption_bands: tuple[FeeBand | tuple[int | None, float] | Mapping[str, object], ...] = ()
    redemption_rates: Mapping[int | None, float] | None = None
    redemption_fee_by_holding_days: Mapping[int | None, float] | None = None
    scenarios: Mapping[str, "FeeSchedule"] | None = None

    def __post_init__(self) -> None:
        supplied_buy_rates = [
            value
            for value in (self.buy_rate, self.buy_fee_rate, self.subscribe_rate)
            if value is not None
        ]
        if supplied_buy_rates:
            buy_rate = _finite_float(supplied_buy_rates[0], "buy fee rate")
            if buy_rate < 0:
                raise PersonalResearchContractError("buy fee rate must be non-negative")
            object.__setattr__(self, "buy_rate", buy_rate)

        bands: list[FeeBand] = []
        for raw in self.redemption_bands:
            if isinstance(raw, FeeBand):
                bands.append(raw)
            elif isinstance(raw, Mapping):
                bands.append(FeeBand(raw.get("max_holding_days"), raw["rate"]))
            else:
                max_days, rate = raw
                bands.append(FeeBand(max_days, rate))
        if self.redemption_rates:
            for max_days, rate in self.redemption_rates.items():
                bands.append(FeeBand(max_days, rate))
        if self.redemption_fee_by_holding_days:
            for max_days, rate in self.redemption_fee_by_holding_days.items():
                bands.append(FeeBand(max_days, rate))
        if self.redemption_rate is not None:
            bands.append(FeeBand(None, self.redemption_rate))
        deduped: dict[int | None, FeeBand] = {}
        for band in bands:
            deduped[band.max_holding_days] = band
        ordered = sorted(
            deduped.values(),
            key=lambda band: (band.max_holding_days is None, band.max_holding_days or 0),
        )
        object.__setattr__(self, "redemption_bands", tuple(ordered))
        if self.scenarios:
            normalized_scenarios: dict[str, FeeSchedule] = {}
            for name, raw in self.scenarios.items():
                normalized_scenarios[str(name)] = (
                    raw if isinstance(raw, FeeSchedule) else FeeSchedule(**dict(raw))
                )
            object.__setattr__(self, "scenarios", normalized_scenarios)

    def redemption_rate_for(self, holding_days: int) -> float | None:
        if holding_days < 1:
            raise PersonalResearchContractError("holding_days must be positive")
        for band in self.redemption_bands:
            if band.max_holding_days is None or holding_days <= band.max_holding_days:
                return band.rate
        return None

    def complete_for(self, holding_days: int) -> bool:
        return self.buy_rate is not None and self.redemption_rate_for(holding_days) is not None

    def to_dict(self) -> dict[str, object]:
        return {
            "buy_rate": self.buy_rate,
            "redemption_bands": [band.to_dict() for band in self.redemption_bands],
            "scenarios": sorted((self.scenarios or {}).keys()),
        }


@dataclass
class HoldingLot:
    lot_id: str
    signal_date: pd.Timestamp
    buy_date: pd.Timestamp
    buy_nav: float
    amount: float
    shares: float
    buy_fee: float
    sell_date: pd.Timestamp | None = None
    sell_nav: float | None = None
    holding_period_days: int | None = None
    gross_proceeds: float | None = None
    redemption_fee: float | None = None
    net_proceeds: float | None = None
    status: str = "data_insufficient"
    reason: str = ""

    def to_dict(self) -> dict[str, object]:
        def _date(value: object) -> str | None:
            return pd.Timestamp(value).strftime("%Y-%m-%d") if value is not None else None

        return {
            "lot_id": self.lot_id,
            "signal_date": _date(self.signal_date),
            "buy_date": _date(self.buy_date),
            "buy_nav": self.buy_nav,
            "amount": self.amount,
            "shares": self.shares,
            "buy_fee": self.buy_fee,
            "sell_date": _date(self.sell_date),
            "sell_nav": self.sell_nav,
            "holding_period_days": self.holding_period_days,
            "gross_proceeds": self.gross_proceeds,
            "redemption_fee": self.redemption_fee,
            "net_proceeds": self.net_proceeds,
            "status": self.status,
            "reason": self.reason,
        }


def _fee_summary(lots: Sequence[HoldingLot], schedule: FeeSchedule | None) -> tuple[float, float, str]:
    if schedule is None:
        return 0.0, 0.0, NET_RETURN_BLOCKED_MISSING_FEE
    buy_fee = 0.0
    redeem_fee = 0.0
    for lot in lots:
        if lot.status != "closed" or lot.holding_period_days is None:
            continue
        if not schedule.complete_for(lot.holding_period_days):
            return 0.0, 0.0, NET_RETURN_BLOCKED_MISSING_FEE
        buy_fee += lot.amount * float(schedule.buy_rate or 0.0)
        redeem_fee += float(lot.gross_proceeds or 0.0) * float(
            schedule.redemption_rate_for(lot.holding_period_days) or 0.0
        )
    return buy_fee, redeem_fee, NET_RETURN_OK


def _summary_for_schedule(
    lots: Sequence[HoldingLot],
    schedule: FeeSchedule | None,
    *,
    timing_assumption: str,
) -> dict[str, object]:
    closed = [lot for lot in lots if lot.status == "closed"]
    all_lots_closed = bool(lots) and len(closed) == len(lots)
    gross_invested = float(sum(lot.amount for lot in closed))
    gross_proceeds = float(sum(float(lot.gross_proceeds or 0.0) for lot in closed))
    gross_return = (
        gross_proceeds / gross_invested - 1.0 if gross_invested > 0 else None
    )
    buy_fee, redemption_fee, fee_status = _fee_summary(lots, schedule)
    if fee_status == NET_RETURN_OK and gross_invested > 0 and all_lots_closed:
        net_invested = gross_invested + buy_fee
        net_proceeds = gross_proceeds - redemption_fee
        net_return = net_proceeds / net_invested - 1.0
        net_twr = net_return
    else:
        net_invested = None
        net_proceeds = None
        net_return = None
        net_twr = None
    if closed and any(lot.status != "closed" for lot in lots):
        data_status = NET_RETURN_DATA_INSUFFICIENT
    elif closed:
        data_status = fee_status
    else:
        data_status = NET_RETURN_DATA_INSUFFICIENT
    if fee_status != NET_RETURN_OK:
        data_status = NET_RETURN_BLOCKED_MISSING_FEE
    holding_periods = [lot.holding_period_days for lot in lots]
    return {
        "gross_price_return": gross_return,
        "gross_twr": gross_return,
        "gross_invested": gross_invested,
        "gross_proceeds": gross_proceeds,
        "buy_fee": buy_fee if fee_status == NET_RETURN_OK else None,
        "redemption_fee": redemption_fee if fee_status == NET_RETURN_OK else None,
        "net_invested": net_invested,
        "net_proceeds": net_proceeds,
        "net_return": net_return,
        "net_twr": net_twr,
        "net_return_status": data_status,
        "timing_assumption": timing_assumption,
        "holding_period_days": (
            holding_periods[0]
            if len(holding_periods) == 1
            else holding_periods
        ),
        "holding_period_days_by_lot": holding_periods,
        "closed_lots": len(closed),
        "data_insufficient_lots": sum(lot.status != "closed" for lot in lots),
        "research_only": True,
        "production_allowed": False,
        "gate_unlock": False,
        "backtest_credibility": "BACKTEST_CREDIBILITY_BLOCKED",
    }


def _build_daily_ledger(
    frame: pd.DataFrame,
    lots: Sequence[HoldingLot],
    schedule: FeeSchedule | None,
) -> pd.DataFrame:
    dates = pd.DatetimeIndex(frame["date"])
    nav = pd.to_numeric(frame["unit_nav"], errors="coerce").to_numpy(dtype=float)
    index_by_date = {pd.Timestamp(value): index for index, value in enumerate(dates)}
    rows: list[dict[str, object]] = []
    for index, (current_date, current_nav) in enumerate(zip(dates, nav)):
        buys = [lot for lot in lots if lot.buy_date == current_date]
        sells = [lot for lot in lots if lot.sell_date == current_date and lot.status == "closed"]
        buy_amount = sum(lot.amount for lot in buys)
        buy_fee = sum(lot.buy_fee for lot in buys)
        gross_sale = sum(float(lot.gross_proceeds or 0.0) for lot in sells)
        redeem_fee = sum(float(lot.redemption_fee or 0.0) for lot in sells)
        open_lots = [
            lot
            for lot in lots
            if index_by_date[lot.buy_date] <= index
            and (lot.status != "closed" or lot.sell_date is None or lot.sell_date > current_date)
        ]
        open_shares = sum(lot.shares for lot in open_lots)
        market_value = open_shares * float(current_nav)
        rows.append(
            {
                "date": current_date,
                "nav": float(current_nav),
                "unit_nav": float(current_nav),
                "amount": float(buy_amount),
                "fee": float(buy_fee + redeem_fee),
                "buy_fee": float(buy_fee),
                "redemption_fee": float(redeem_fee),
                "cash_flow": float(buy_amount + buy_fee - gross_sale + redeem_fee),
                "shares_bought": float(sum(lot.shares for lot in buys)),
                "shares_sold": float(sum(lot.shares for lot in sells)),
                "total_shares": float(open_shares),
                "invested": float(sum(lot.amount + lot.buy_fee for lot in lots if lot.buy_date <= current_date)),
                "market_value": float(market_value),
                "gross_sale_proceeds": float(gross_sale),
                "net_sale_proceeds": float(gross_sale - redeem_fee),
                "lot_count_open": len(open_lots),
            }
        )
    daily = pd.DataFrame(rows)
    daily["profit"] = (
        daily["market_value"]
        + daily["net_sale_proceeds"].cumsum()
        - daily["invested"]
    )
    daily["return_pct"] = np.where(
        daily["invested"] > 0,
        (daily["market_value"] + daily["net_sale_proceeds"].cumsum())
        / daily["invested"]
        - 1.0,
        np.nan,
    )
    daily["portfolio_return"] = daily["return_pct"].diff()
    daily.attrs["execution_nav_basis"] = "unit_nav"
    daily.attrs["fee_schedule"] = schedule.to_dict() if schedule is not None else None
    return daily


def _time_weighted_return(
    frame: pd.DataFrame,
    lots: Sequence[HoldingLot],
    schedule: FeeSchedule | None = None,
) -> float | None:
    """Calculate a daily time-weighted chain for fully closed lots.

    Contributions and redemptions are removed from the return denominator; a
    fee remains a portfolio cost.  Incomplete lots intentionally produce no
    TWR because their terminal observation is not known.
    """
    if not lots or any(lot.status != "closed" for lot in lots):
        return None
    if schedule is not None and any(
        lot.holding_period_days is None
        or not schedule.complete_for(lot.holding_period_days)
        or lot.net_proceeds is None
        for lot in lots
    ):
        return None

    dates = pd.DatetimeIndex(frame["date"])
    nav = pd.to_numeric(frame["unit_nav"], errors="coerce").to_numpy(dtype=float)
    compounded = 1.0
    previous_value = 0.0
    for current_date, current_nav in zip(dates, nav):
        held_before_flow = [
            lot
            for lot in lots
            if lot.buy_date < current_date
            and (lot.sell_date is None or lot.sell_date >= current_date)
        ]
        bought = [lot for lot in lots if lot.buy_date == current_date]
        sold = [lot for lot in lots if lot.sell_date == current_date]
        held_after_flow = [
            lot
            for lot in lots
            if lot.buy_date <= current_date
            and (lot.sell_date is None or lot.sell_date > current_date)
        ]

        before_flow_value = sum(lot.shares * float(current_nav) for lot in held_before_flow)
        after_flow_value = sum(lot.shares * float(current_nav) for lot in held_after_flow)
        buy_cash = sum(
            lot.amount + (lot.buy_fee if schedule is not None else 0.0)
            for lot in bought
        )
        sale_cash = sum(
            float(
                lot.net_proceeds
                if schedule is not None
                else lot.gross_proceeds or 0.0
            )
            for lot in sold
        )

        if previous_value > 0:
            market_factor = before_flow_value / previous_value
        elif before_flow_value == 0:
            market_factor = 1.0
        else:
            return None

        flow_denominator = before_flow_value + buy_cash
        flow_numerator = after_flow_value + sale_cash
        if flow_denominator > 0:
            flow_factor = flow_numerator / flow_denominator
        elif flow_numerator == 0:
            flow_factor = 1.0
        else:
            return None
        factor = market_factor * flow_factor
        if not math.isfinite(factor) or factor < 0:
            return None
        compounded *= factor
        previous_value = after_flow_value
    return compounded - 1.0


def replay_personal_lots(
    frame: pd.DataFrame,
    amounts: Sequence[float] | pd.Series,
    *,
    contract: PersonalResearchContract | None = None,
    fee_schedule: FeeSchedule | None = None,
    input_manifest: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Replay signal-day amounts using next-observation unit-NAV execution."""
    contract = contract or DEFAULT_PERSONAL_RESEARCH_CONTRACT
    validated = contract.validate_frame(frame)
    amount_values = pd.to_numeric(pd.Series(amounts), errors="coerce").to_numpy(dtype=float)
    if len(amount_values) != len(validated):
        raise PersonalResearchContractError("amounts must align with NAV observations")
    if not np.isfinite(amount_values).all() or (amount_values < 0).any():
        raise PersonalResearchContractError("amounts must be finite and non-negative")

    nav_series = pd.Series(
        pd.to_numeric(validated["unit_nav"], errors="coerce").to_numpy(dtype=float),
        index=pd.DatetimeIndex(validated["date"]),
    )
    nav_series.attrs = dict(validated.attrs)
    if input_manifest is not None and input_manifest.get("manifest_sha256"):
        manifest_hash = str(input_manifest["manifest_sha256"])
    else:
        manifest_hash = input_manifest_sha256_for_nav(
            {"PERSONAL": nav_series},
            config={
                "contract": contract.to_dict(),
                "fee_schedule": fee_schedule.to_dict() if fee_schedule is not None else None,
            },
            extra={"amounts": [float(value) for value in amount_values]},
        )

    dates = pd.DatetimeIndex(validated["date"])
    nav = pd.to_numeric(validated["unit_nav"], errors="coerce").to_numpy(dtype=float)
    availability_column = next(
        (
            column
            for column in ("available_at", "available_date", "publication_at", "publication_date")
            if column in validated.columns
        ),
        None,
    )

    def _available_on_observation(index: int) -> bool:
        if availability_column is None:
            return True
        try:
            available = pd.Timestamp(validated.iloc[index][availability_column])
            return available.normalize() <= dates[index]
        except (TypeError, ValueError):
            return False

    lots: list[HoldingLot] = []
    for signal_index, amount in enumerate(amount_values):
        if amount <= 0:
            continue
        buy_candidates = [
            index
            for index in range(signal_index + 1, len(validated))
            if _available_on_observation(index)
        ]
        if not buy_candidates:
            continue
        buy_index = buy_candidates[0]
        signal_date = dates[signal_index]
        buy_date = dates[buy_index]
        buy_nav = float(nav[buy_index])
        buy_fee = (
            float(amount) * float(fee_schedule.buy_rate)
            if fee_schedule is not None and fee_schedule.buy_rate is not None
            else 0.0
        )
        lot = HoldingLot(
            lot_id=f"lot-{len(lots) + 1:06d}",
            signal_date=signal_date,
            buy_date=buy_date,
            buy_nav=buy_nav,
            amount=float(amount),
            shares=float(amount) / buy_nav,
            buy_fee=buy_fee,
        )
        deadline = buy_date + timedelta(days=int(contract.max_holding_days))
        eligible = np.array(
            [
                index
                for index in range(buy_index + 1, len(validated))
                if dates[index] <= deadline and _available_on_observation(index)
            ],
            dtype=int,
        )
        if len(eligible) == 0:
            lot.reason = "no_qualified_sell_nav_within_max_holding_days"
        else:
            sell_index = int(eligible[-1])
            lot.sell_date = dates[sell_index]
            lot.sell_nav = float(nav[sell_index])
            lot.holding_period_days = int((lot.sell_date - buy_date).days)
            lot.gross_proceeds = lot.shares * lot.sell_nav
            if fee_schedule is not None and fee_schedule.complete_for(lot.holding_period_days):
                rate = float(fee_schedule.redemption_rate_for(lot.holding_period_days) or 0.0)
                lot.redemption_fee = lot.gross_proceeds * rate
                lot.net_proceeds = lot.gross_proceeds - lot.redemption_fee
            lot.status = "closed"
        lots.append(lot)

    summary = _summary_for_schedule(
        lots,
        fee_schedule,
        timing_assumption=contract.timing_assumption(validated),
    )
    summary["gross_twr"] = _time_weighted_return(validated, lots)
    if summary["net_return_status"] == NET_RETURN_OK:
        summary["net_twr"] = _time_weighted_return(validated, lots, fee_schedule)
    else:
        summary["net_twr"] = None
    daily = _build_daily_ledger(validated, lots, fee_schedule)
    daily_ledger = json.loads(
        daily.to_json(orient="records", date_format="iso")
    )
    summary["contract"] = contract.to_dict()
    summary["fee_schedule"] = fee_schedule.to_dict() if fee_schedule is not None else None
    scenarios: dict[str, object] = {}
    if fee_schedule is not None:
        scenarios["base"] = {
            "net_return": summary["net_return"],
            "net_twr": summary["net_twr"],
            "net_return_status": summary["net_return_status"],
            "fee_schedule": fee_schedule.to_dict(),
        }
        for name, scenario in sorted((fee_schedule.scenarios or {}).items()):
            scenario_summary = _summary_for_schedule(
                lots,
                scenario,
                timing_assumption=contract.timing_assumption(validated),
            )
            scenarios[str(name)] = {
                "net_return": scenario_summary["net_return"],
                "net_twr": (
                    _time_weighted_return(validated, lots, scenario)
                    if scenario_summary["net_return_status"] == NET_RETURN_OK
                    else None
                ),
                "net_return_status": scenario_summary["net_return_status"],
                "fee_schedule": scenario.to_dict(),
            }
    else:
        scenarios["base"] = {
            "net_return": None,
            "net_twr": None,
            "net_return_status": NET_RETURN_BLOCKED_MISSING_FEE,
        }
    summary["fee_scenarios"] = scenarios
    summary.update(
        research_contract_fields(
            input_manifest_sha256=manifest_hash,
            return_basis=contract.return_basis,
            timing_contract={
                "signal_timing": "signal_observation_date",
                "decision_timing": "signal_date",
                "execution_timing": contract.execution_policy,
                "valuation_timing": "buy_and_sell_observation_dates",
                "publication_timing": "available_timestamp_or_next_observation_assumption",
                "available_timing": contract.missing_availability_policy,
            },
        )
    )
    summary.update(
        {
            "source_approval_status": "not_approved",
            "backtest_credibility": BACKTEST_CREDIBILITY_BLOCKED,
            "input_manifest_sha256": manifest_hash,
        }
    )
    daily.attrs.update(
        {
            "calculation_status": "RESEARCH_CONTRACT_VERIFIED",
            "source_evidence_status": "not_proven",
            "gate_snapshot": dict(summary["gate_snapshot"]),
            "input_manifest_sha256": manifest_hash,
            "return_basis": contract.return_basis,
            "timing_contract": dict(summary["timing_contract"]),
            "research_only": True,
            "production_allowed": False,
        }
    )
    return {
        "summary": summary,
        "daily": daily,
        "daily_ledger": daily_ledger,
        "lots": [lot.to_dict() for lot in lots],
        "period_ledger": [lot.to_dict() for lot in lots],
        "calculation_status": "RESEARCH_CONTRACT_VERIFIED",
        "source_evidence_status": "not_proven",
        "gate_snapshot": dict(summary["gate_snapshot"]),
        "input_manifest_sha256": manifest_hash,
        "return_basis": contract.return_basis,
        "timing_contract": dict(summary["timing_contract"]),
        "backtest_credibility": BACKTEST_CREDIBILITY_BLOCKED,
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
    }


def calculate_personal_research_returns(
    frame: pd.DataFrame,
    amounts: Sequence[float] | pd.Series,
    *,
    contract: PersonalResearchContract | None = None,
    fee_schedule: FeeSchedule | None = None,
    input_manifest: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Public name for the deterministic short-holding replay."""
    return replay_personal_lots(
        frame,
        amounts,
        contract=contract,
        fee_schedule=fee_schedule,
        input_manifest=input_manifest,
    )


def next_available_nav(
    frame: pd.DataFrame,
    signal_date: object,
    *,
    contract: PersonalResearchContract | None = None,
) -> pd.Series | None:
    """Functional wrapper for the contract's strict next-observation rule."""
    return (contract or DEFAULT_PERSONAL_RESEARCH_CONTRACT).next_available_observation(
        frame,
        signal_date,
    )


__all__ = [
    "DEFAULT_PERSONAL_RESEARCH_CONTRACT",
    "FeeBand",
    "FeeSchedule",
    "HoldingLot",
    "InputManifestMismatch",
    "NET_RETURN_BLOCKED_MISSING_FEE",
    "NET_RETURN_DATA_INSUFFICIENT",
    "NET_RETURN_OK",
    "PERSONAL_RESEARCH_RETURN_BASIS",
    "PersonalResearchContract",
    "PersonalResearchContractError",
    "calculate_personal_research_returns",
    "next_available_nav",
    "replay_personal_lots",
]
