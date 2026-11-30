"""Deterministic V1 status evaluation for industry-report signals."""

from __future__ import annotations

import calendar
import json
import math
from datetime import date, datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_PATH = ROOT / "config" / "report_signal_policy_v1.json"
RESEARCH_FLAGS = {
    "research_only": True,
    "trade_execution": False,
    "gate_unlock": False,
    "production_allowed": False,
}


class ReportSignalPolicyError(ValueError):
    """Raised when the V1 policy input or configuration is malformed."""


def _parse_date(value: Any, field: str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError) as exc:
        raise ReportSignalPolicyError(f"invalid {field}: {value!r}") from exc


def _finite(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ReportSignalPolicyError(f"{field} must be numeric")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ReportSignalPolicyError(f"{field} must be numeric") from exc
    if not math.isfinite(number):
        raise ReportSignalPolicyError(f"{field} must be finite")
    return number


def _bool(value: Any, field: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in {"true", "false"}:
        return value.strip().lower() == "true"
    raise ReportSignalPolicyError(f"{field} must be boolean")


def add_months(value: date, months: int) -> date:
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def load_signal_policy(path: Path | str = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    config_path = Path(path)
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReportSignalPolicyError(
            f"cannot read signal policy: {config_path}"
        ) from exc
    if not isinstance(config, dict):
        raise ReportSignalPolicyError("signal policy root must be an object")
    if (
        config.get("research_only") is not True
        or config.get("trade_execution") is not False
    ):
        raise ReportSignalPolicyError("signal policy must remain research-only")
    for section in ("confirmation", "overheat", "risk"):
        if not isinstance(config.get(section), dict):
            raise ReportSignalPolicyError(
                f"signal policy lacks object section: {section}"
            )
    return config


def _normalize_etf_history(
    rows: Sequence[Mapping[str, Any]], as_of: date
) -> pd.DataFrame:
    normalized: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise ReportSignalPolicyError(f"ETF history row {index} is not an object")
        day = _parse_date(
            row.get("date", row.get("日期")), f"ETF history date[{index}]"
        )
        if day > as_of:
            continue
        pct_value = row.get("pct_change_pct", row.get("涨跌幅"))
        turnover_value = row.get("turnover_pct", row.get("换手率"))
        normalized.append(
            {
                "date": day,
                "pct_change_pct": _finite(pct_value, f"ETF pct change[{day}]"),
                "turnover_pct": _finite(turnover_value, f"ETF turnover[{day}]"),
            }
        )
    frame = pd.DataFrame(normalized)
    if frame.empty:
        return frame
    if frame["date"].duplicated().any():
        raise ReportSignalPolicyError("ETF history contains duplicate dates")
    return frame.sort_values("date").reset_index(drop=True)


def build_etf_metrics(
    rows: Sequence[Mapping[str, Any]],
    *,
    as_of: str | date,
    policy_config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    config = policy_config or load_signal_policy()
    cutoff = _parse_date(as_of, "as_of")
    frame = _normalize_etf_history(rows, cutoff)
    confirmation = config["confirmation"]
    return_days = int(confirmation["etf_return_window_trading_days"])
    turnover_days = int(confirmation["turnover_average_days"])
    history_days = int(confirmation["turnover_history_days"])
    output: dict[str, Any] = {
        "history_end": frame["date"].iloc[-1].isoformat() if not frame.empty else None,
        "history_days": len(frame),
        "trading_dates": frame["date"].astype(str).tolist(),
        "return_window_trading_days": return_days,
        "return_pct": None,
        "turnover_average_days": turnover_days,
        "turnover_avg_pct": None,
        "turnover_history_days": history_days,
        "turnover_percentile": None,
        "available": False,
        "missing": [],
    }
    if len(frame) < return_days:
        output["missing"].append("insufficient_etf_return_history")
    else:
        returns = frame["pct_change_pct"].tail(return_days) / 100.0
        output["return_pct"] = float(((1.0 + returns).prod() - 1.0) * 100.0)
    if len(frame) < history_days:
        output["missing"].append("insufficient_etf_turnover_history")
    else:
        rolling_avg = (
            frame["turnover_pct"]
            .rolling(turnover_days, min_periods=turnover_days)
            .mean()
        )
        current = rolling_avg.iloc[-1]
        comparison = rolling_avg.tail(history_days).dropna()
        if pd.isna(current) or comparison.empty:
            output["missing"].append("insufficient_etf_turnover_history")
        else:
            output["turnover_avg_pct"] = float(current)
            output["turnover_percentile"] = float(
                (comparison <= current).mean() * 100.0
            )
    output["available"] = not output["missing"]
    return output


def _normalize_report(
    row: Mapping[str, Any], as_of: date, index: int
) -> dict[str, Any]:
    published = _parse_date(
        row.get("published_at", row.get("date")),
        f"report date[{index}]",
    )
    report_id = str(row.get("report_id", row.get("id", ""))).strip()
    broker = str(row.get("broker", "")).strip()
    if not report_id:
        raise ReportSignalPolicyError(f"report[{index}] lacks report_id")
    scope = str(row.get("scope", "industry")).strip()
    holding_code = str(row.get("holding_code", "")).strip()
    if scope not in {"industry", "holding"}:
        raise ReportSignalPolicyError(f"report[{index}] has invalid scope: {scope}")
    if scope == "industry" and not broker:
        raise ReportSignalPolicyError(f"industry report {report_id} lacks broker")
    result = {
        "report_id": report_id,
        "published_at": published.isoformat(),
        "broker": broker,
        "title": str(row.get("title", "")).strip(),
        "scope": scope,
        "holding_code": holding_code,
        "evidence_score": int(
            round(_finite(row.get("evidence_score"), f"evidence_score[{report_id}]"))
        ),
        "trend_direction": str(row.get("trend_direction", "")).strip(),
        "hit_policy_signal": _bool(
            row.get("hit_policy_signal"), f"hit_policy_signal[{report_id}]"
        ),
        "risk_alert": _bool(row.get("risk_alert"), f"risk_alert[{report_id}]"),
    }
    if result["evidence_score"] not in range(1, 6):
        raise ReportSignalPolicyError(f"evidence_score out of range for {report_id}")
    if result["trend_direction"] not in {"恶化", "持平", "改善"}:
        raise ReportSignalPolicyError(f"invalid trend_direction for {report_id}")
    return result


def _window_dates(trading_dates: Sequence[str], count: int) -> list[str]:
    return list(trading_dates[-count:]) if count > 0 else []


def _report_counts(
    by_date: Mapping[str, Any] | None,
    dates: Sequence[str],
) -> tuple[dict[str, int], bool]:
    if by_date is None:
        return {}, False
    result: dict[str, int] = {}
    complete = True
    for day in dates:
        if day not in by_date:
            complete = False
            continue
        raw_count = by_date[day]
        if isinstance(raw_count, bool):
            raise ReportSignalPolicyError(f"invalid report count for {day}")
        try:
            count = int(raw_count)
        except (TypeError, ValueError) as exc:
            raise ReportSignalPolicyError(f"invalid report count for {day}") from exc
        if count < 0:
            raise ReportSignalPolicyError(f"negative report count for {day}")
        result[day] = count
    return result, complete


def _compound_pct(values: Sequence[float]) -> float:
    return float(((1.0 + pd.Series(values, dtype=float) / 100.0).prod() - 1.0) * 100.0)


def evaluate_signal_state(
    state: Mapping[str, Any],
    *,
    policy_config: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate one SW industry as of a date without future reporting data."""

    config = policy_config or load_signal_policy()
    as_of = _parse_date(state.get("as_of"), "as_of")
    industry = state.get("industry")
    if not isinstance(industry, Mapping):
        raise ReportSignalPolicyError("state.industry must be an object")
    level = str(industry.get("sw_level", "")).strip().lower()
    if level not in {"l1", "l2"}:
        raise ReportSignalPolicyError("industry.sw_level must be l1 or l2")
    if (
        not str(industry.get("sw_code", "")).strip()
        or not str(industry.get("sw_name", "")).strip()
    ):
        raise ReportSignalPolicyError(
            "industry.sw_code and industry.sw_name are required"
        )

    metrics = build_etf_metrics(
        state.get("etf_history") or [],
        as_of=as_of,
        policy_config=config,
    )
    trading_dates = list(metrics["trading_dates"])
    confirm_cfg = config["confirmation"]
    overheat_cfg = config["overheat"]
    risk_cfg = config["risk"]
    report_window = _window_dates(
        trading_dates, int(confirm_cfg["report_window_trading_days"])
    )
    baseline_window = int(overheat_cfg["baseline_window_trading_days"])
    baseline_dates = (
        trading_dates[-(len(report_window) + baseline_window) : -len(report_window)]
        if len(report_window)
        and len(trading_dates) >= len(report_window) + baseline_window
        else []
    )

    future_rows_excluded = 0
    reports: list[dict[str, Any]] = []
    for index, raw in enumerate(state.get("reports") or []):
        if not isinstance(raw, Mapping):
            raise ReportSignalPolicyError(f"report[{index}] is not an object")
        row_date = _parse_date(
            raw.get("published_at", raw.get("date")), f"report date[{index}]"
        )
        if row_date > as_of:
            future_rows_excluded += 1
            continue
        reports.append(_normalize_report(raw, as_of, index))

    counts_by_date = state.get("report_counts_by_date")
    if counts_by_date is not None and not isinstance(counts_by_date, Mapping):
        raise ReportSignalPolicyError("report_counts_by_date must be an object")
    current_counts, current_coverage = _report_counts(counts_by_date, report_window)
    baseline_counts, baseline_coverage = _report_counts(counts_by_date, baseline_dates)
    audit_complete = bool(state.get("report_audit_complete", True))
    current_reports = [
        row
        for row in reports
        if row["scope"] == "industry" and row["published_at"] in report_window
    ]
    if current_coverage:
        expected_current = sum(current_counts.values())
        if audit_complete and expected_current != len(current_reports):
            raise ReportSignalPolicyError(
                "raw current-window report count does not match audited report rows"
            )

    qualifying = [
        row
        for row in current_reports
        if row["evidence_score"] >= int(confirm_cfg["min_evidence_score"])
        and row["hit_policy_signal"]
    ]
    qualifying_brokers = sorted({row["broker"] for row in qualifying})
    report_confirm_ok = len(qualifying_brokers) >= int(
        confirm_cfg["min_independent_brokers"]
    )
    etf_return = metrics["return_pct"]
    turnover_percentile = metrics["turnover_percentile"]
    market_confirm_ok = (
        etf_return is not None
        and etf_return < float(confirm_cfg["max_etf_return_pct"])
        and turnover_percentile is not None
        and turnover_percentile < float(confirm_cfg["max_turnover_percentile"])
    )

    policy = state.get("policy")
    if not isinstance(policy, Mapping):
        raise ReportSignalPolicyError("state.policy must be an object")
    policy_published = _parse_date(policy.get("published_at"), "policy.published_at")
    if policy_published > as_of:
        raise ReportSignalPolicyError("policy.published_at is after as_of")
    raw_valid_months = policy.get("valid_months")
    if isinstance(raw_valid_months, bool) or not isinstance(raw_valid_months, int):
        raise ReportSignalPolicyError(
            "policy.valid_months must be an integer from 3 to 12"
        )
    valid_months = raw_valid_months
    if valid_months not in range(3, 13):
        raise ReportSignalPolicyError(
            "policy.valid_months must be an integer from 3 to 12"
        )
    policy_expiry = add_months(policy_published, valid_months)
    confirmed_at_raw = policy.get("confirmed_at")
    confirmed_at = (
        _parse_date(confirmed_at_raw, "policy.confirmed_at")
        if confirmed_at_raw not in (None, "")
        else None
    )
    if confirmed_at is not None and confirmed_at > as_of:
        raise ReportSignalPolicyError("policy.confirmed_at is after as_of")
    if confirmed_at is not None and confirmed_at > policy_expiry:
        raise ReportSignalPolicyError("policy.confirmed_at is after policy expiry")
    policy_valid = as_of <= policy_expiry
    confirmed_current = bool(
        policy_valid
        and report_confirm_ok
        and market_confirm_ok
        and current_coverage
        and audit_complete
        and metrics["available"]
    )
    confirmation_seen = confirmed_at is not None or confirmed_current
    policy_expired = as_of > policy_expiry and not confirmation_seen

    current_count = sum(current_counts.values()) if current_coverage else None
    baseline_avg = (
        sum(baseline_counts.values()) / len(baseline_dates)
        if baseline_coverage and baseline_dates
        else None
    )
    count_multiple = (
        float("inf")
        if baseline_avg == 0 and current_count and current_count > 0
        else (
            current_count / baseline_avg
            if baseline_avg and current_count is not None
            else None
        )
    )
    count_surge = bool(
        current_count is not None
        and baseline_avg is not None
        and current_count >= float(overheat_cfg["multiple"]) * baseline_avg
        and current_count > 0
    )
    etf_hot = bool(
        (
            etf_return is not None
            and etf_return >= float(overheat_cfg["etf_return_threshold_pct"])
        )
        or (
            turnover_percentile is not None
            and turnover_percentile
            >= float(overheat_cfg["turnover_percentile_threshold"])
        )
    )
    overheated = bool(
        current_coverage
        and baseline_coverage
        and audit_complete
        and metrics["available"]
        and count_surge
        and etf_hot
    )

    industry_risk_counts: dict[str, int] = {}
    for row in current_reports:
        if row["risk_alert"]:
            industry_risk_counts[row["published_at"]] = (
                industry_risk_counts.get(row["published_at"], 0) + 1
            )
    industry_risk_threshold = int(risk_cfg["industry_risk_reports_per_day"])
    industry_risk_dates = sorted(
        day
        for day, count in industry_risk_counts.items()
        if count >= industry_risk_threshold
    )
    industry_risk_count = max(industry_risk_counts.values(), default=0)
    industry_risk = bool(industry_risk_dates)

    fund_risk = state.get("fund_risk")
    if fund_risk is None:
        fund_risk = {}
    if not isinstance(fund_risk, Mapping):
        raise ReportSignalPolicyError("state.fund_risk must be an object")
    holdings = fund_risk.get("top_holdings") or []
    if not isinstance(holdings, list):
        raise ReportSignalPolicyError("fund_risk.top_holdings must be a list")
    top_codes = {
        str(item.get("code", item.get("stock_code", ""))).strip()
        for item in holdings[: int(risk_cfg["top_holding_count"])]
        if isinstance(item, Mapping)
    }
    holding_reports = fund_risk.get("holding_reports") or []
    holding_risk_ids: list[str] = []
    for index, raw in enumerate(holding_reports):
        if not isinstance(raw, Mapping):
            raise ReportSignalPolicyError(f"holding_report[{index}] is not an object")
        holding_date = _parse_date(raw.get("date"), f"holding_report date[{index}]")
        if holding_date > as_of:
            future_rows_excluded += 1
            continue
        if holding_date.isoformat() not in report_window:
            continue
        code = str(raw.get("holding_code", raw.get("code", ""))).strip()
        if code in top_codes and _bool(raw.get("risk_alert"), "holding risk_alert"):
            holding_risk_ids.append(str(raw.get("report_id", raw.get("id", ""))))
    holding_risk = bool(top_codes) and bool(holding_risk_ids)

    nav_rows = fund_risk.get("nav_comparison") or []
    nav_normalized: list[dict[str, Any]] = []
    for index, raw in enumerate(nav_rows):
        if not isinstance(raw, Mapping):
            raise ReportSignalPolicyError(f"nav_comparison[{index}] is not an object")
        row_date = _parse_date(raw.get("date"), f"nav_comparison date[{index}]")
        if row_date > as_of:
            future_rows_excluded += 1
            continue
        nav_normalized.append(
            {
                "date": row_date.isoformat(),
                "actual": _finite(raw.get("actual_return_pct"), "actual_return_pct"),
                "estimated": _finite(
                    raw.get("estimated_return_pct"), "estimated_return_pct"
                ),
            }
        )
    nav_normalized.sort(key=lambda item: item["date"])
    nav_days = int(risk_cfg["nav_deviation_days"])
    nav_last = nav_normalized[-nav_days:]
    nav_dates_complete = (
        len(nav_last) == nav_days
        and [item["date"] for item in nav_last] == trading_dates[-nav_days:]
    )
    daily_nav_errors = [abs(item["actual"] - item["estimated"]) for item in nav_last]
    consecutive_daily_nav_error = bool(
        nav_dates_complete
        and all(
            error > float(risk_cfg["daily_nav_error_pct"]) for error in daily_nav_errors
        )
    )
    actual_cumulative = (
        _compound_pct([item["actual"] for item in nav_last]) if nav_last else None
    )
    estimated_cumulative = (
        _compound_pct([item["estimated"] for item in nav_last]) if nav_last else None
    )
    cumulative_nav_error = (
        abs(actual_cumulative - estimated_cumulative)
        if actual_cumulative is not None and estimated_cumulative is not None
        else None
    )
    cumulative_nav_trigger = bool(
        nav_dates_complete
        and cumulative_nav_error is not None
        and cumulative_nav_error > float(risk_cfg["cumulative_nav_error_pct"])
    )
    nav_deviation = consecutive_daily_nav_error or cumulative_nav_trigger

    position_return = fund_risk.get("position_return_pct")
    position_return_pct = (
        _finite(position_return, "position_return_pct")
        if position_return not in (None, "")
        else None
    )
    stop_loss = bool(
        position_return_pct is not None
        and position_return_pct <= float(risk_cfg["stop_loss_pct"])
    )

    risk_checks = {
        "industry_single_day_risk_reports": industry_risk,
        "top_holding_risk_report": holding_risk,
        "nav_deviation": nav_deviation,
        "policy_expired_without_confirmation": policy_expired,
        "stop_loss": stop_loss,
    }
    risk_triggered = any(risk_checks.values())
    risk_data_availability = {
        "top_holdings_supplied": "top_holdings" in fund_risk,
        "holding_reports_supplied": "holding_reports" in fund_risk,
        "nav_comparison_complete_for_last_5_trading_days": nav_dates_complete,
        "position_return_supplied": position_return_pct is not None,
    }
    risk_data_complete = all(risk_data_availability.values())
    confirmation_evaluable = (
        current_coverage
        and audit_complete
        and metrics["available"]
        and len(report_window) == int(confirm_cfg["report_window_trading_days"])
    )
    overheat_evaluable = (
        current_coverage
        and baseline_coverage
        and audit_complete
        and metrics["available"]
        and len(baseline_dates) == baseline_window
    )

    reason_codes: list[str] = []
    if risk_triggered:
        status = "risk_alert"
        action = "立刻停投 / 触发警报"
        reason_codes.extend(name for name, fired in risk_checks.items() if fired)
    elif overheated:
        status = "overheated"
        action = "暂停定投 / 分批卖出"
        reason_codes.extend(["report_volume_spike", "etf_hot"])
    elif confirmed_current and risk_data_complete:
        status = "confirmed"
        action = "可开启 / 维持定投"
        reason_codes.extend(
            ["independent_broker_confirmation", "etf_return_ok", "turnover_ok"]
        )
    elif not confirmation_evaluable or not overheat_evaluable or not risk_data_complete:
        status = "insufficient_data"
        action = "仅观察 / 等待数据补齐"
        if not current_coverage or not baseline_coverage:
            reason_codes.append("report_coverage_incomplete")
        if not audit_complete:
            reason_codes.append("report_audit_incomplete")
        if not metrics["available"]:
            reason_codes.extend(metrics["missing"])
        if not risk_data_complete:
            reason_codes.append("risk_data_incomplete")
    else:
        status = "waiting_confirmation"
        action = "仅观察 / 等待验证据"
        if not report_confirm_ok:
            reason_codes.append("independent_broker_confirmation_missing")
        if etf_return is None or etf_return >= float(confirm_cfg["max_etf_return_pct"]):
            reason_codes.append("etf_return_not_confirming")
        if turnover_percentile is None or turnover_percentile >= float(
            confirm_cfg["max_turnover_percentile"]
        ):
            reason_codes.append("turnover_not_confirming")

    return {
        "schema": "report-signal-status-v1",
        "policy_id": config.get("policy_id"),
        "as_of": as_of.isoformat(),
        "industry": {
            "sw_level": level,
            "sw_code": str(industry.get("sw_code")),
            "sw_name": str(industry.get("sw_name")),
            "sw_parent": industry.get("sw_parent"),
            "etf_code": industry.get("etf_code"),
        },
        "status": status,
        "action": action,
        "reason_codes": sorted(set(reason_codes)),
        "policy": {
            "published_at": policy_published.isoformat(),
            "valid_months": valid_months,
            "expiry_date": policy_expiry.isoformat(),
            "confirmed_at": confirmed_at.isoformat() if confirmed_at else None,
            "confirmed_current": confirmed_current,
        },
        "confirmation": {
            "report_window_trading_days": report_window,
            "independent_qualifying_brokers": qualifying_brokers,
            "report_condition_met": report_confirm_ok,
            "etf_10d_return_pct": etf_return,
            "turnover_5d_percentile": turnover_percentile,
            "etf_condition_met": market_confirm_ok,
        },
        "overheat": {
            "current_5d_report_count": current_count,
            "prior_60d_daily_average": baseline_avg,
            "count_multiple": count_multiple,
            "etf_hot": etf_hot,
        },
        "risk": {
            "checks": risk_checks,
            "data_availability": risk_data_availability,
            "data_complete": risk_data_complete,
            "industry_risk_report_counts_by_date": industry_risk_counts,
            "industry_single_day_risk_report_max": industry_risk_count,
            "industry_risk_trigger_dates": industry_risk_dates,
            "top_holding_risk_report_ids": holding_risk_ids,
            "nav_daily_errors_pct": daily_nav_errors,
            "nav_cumulative_error_pct": cumulative_nav_error,
            "position_return_pct": position_return_pct,
        },
        "etf": metrics,
        "future_rows_excluded": future_rows_excluded,
        **RESEARCH_FLAGS,
    }
