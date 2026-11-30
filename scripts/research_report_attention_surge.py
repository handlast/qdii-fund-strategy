"""Research the report_attention_surge factor against local fund NAVs.

This is a research-only script. It reads the generated sector-density and
report-heat JSON plus local NAV CSVs, and writes comparison tables for the
absolute-count and market-share versions of the attention event.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from scripts.report_mine import (
    REPORT_ATTENTION_LOOKBACK,
    REPORT_ATTENTION_MIN_COUNT,
    REPORT_ATTENTION_MULTIPLE,
)
from scripts.research_tfr_a_share_sector_policy import (
    ROUTES,
    load_nav_wide,
    matching_routes_from_text,
    min_forward_funds,
    select_theme_pools,
)

RESULTS_DIR = _ROOT / "results" / "research"
DATE_JSON_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\.json$")
TEST_START = pd.Timestamp("2025-01-01")
HORIZONS = (5, 10, 20)


def _number(value: object) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return 0.0
    return result if math.isfinite(result) else 0.0


def _date_from_name(path: Path) -> pd.Timestamp | None:
    if not DATE_JSON_RE.match(path.name):
        return None
    parsed = pd.to_datetime(path.stem, errors="coerce")
    if pd.isna(parsed):
        return None
    return pd.Timestamp(parsed).normalize()


def _load_market_counts(data_dir: Path) -> dict[pd.Timestamp, int]:
    result: dict[pd.Timestamp, int] = {}
    for path in sorted((data_dir / "factor" / "daily" / "report_heat").glob("*.json")):
        dt = _date_from_name(path)
        if dt is None:
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        result[dt] = int(_number(payload.get("report_count")))
    return result


def _raw_date_bounds(data_dir: Path) -> tuple[pd.Timestamp | None, pd.Timestamp | None]:
    dates = [
        _date_from_name(path)
        for path in (data_dir / "reports" / "raw_json").glob("*.json")
    ]
    valid_dates = sorted(dt for dt in dates if dt is not None)
    if not valid_dates:
        return None, None
    return valid_dates[0], valid_dates[-1]


def _load_route_days(
    data_dir: Path,
    start: pd.Timestamp | None = None,
    end: pd.Timestamp | None = None,
) -> dict[str, pd.DataFrame]:
    market_counts = _load_market_counts(data_dir)
    raw: dict[tuple[str, pd.Timestamp], dict[str, object]] = {}
    density_dir = data_dir / "factor" / "daily" / "sector_density"
    for path in sorted(density_dir.glob("*.json")):
        dt = _date_from_name(path)
        if dt is None or (start is not None and dt < start) or (end is not None and dt > end):
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        sectors = payload.get("sectors")
        if not isinstance(sectors, list):
            continue
        for sector_row in sectors:
            if not isinstance(sector_row, dict):
                continue
            sector = str(sector_row.get("sector") or "").strip()
            if not sector:
                continue
            for route in matching_routes_from_text(sector):
                key = (route.route_id, dt)
                aggregate = raw.setdefault(
                    key,
                    {
                        "route_id": route.route_id,
                        "date": dt,
                        "route_count": 0.0,
                        "raw_surge": False,
                        "surge_sectors": [],
                    },
                )
                aggregate["route_count"] = _number(aggregate["route_count"]) + _number(
                    sector_row.get("report_count")
                )
                if int(_number(sector_row.get("report_attention_surge"))) == 1:
                    aggregate["raw_surge"] = True
                    cast_sectors = aggregate["surge_sectors"]
                    if isinstance(cast_sectors, list):
                        cast_sectors.append(sector)

    observation_dates = sorted(
        dt for dt, count in market_counts.items()
        if count > 0 and (start is None or dt >= start) and (end is None or dt <= end)
    )
    route_days: dict[str, pd.DataFrame] = {}
    for route in ROUTES:
        if route.route_id == "broad_index":
            continue
        rows: list[dict[str, object]] = []
        for index, dt in enumerate(observation_dates):
            aggregate = raw.get((route.route_id, dt), {})
            route_count = _number(aggregate.get("route_count"))
            market_count = market_counts[dt]
            previous_dates = observation_dates[max(0, index - REPORT_ATTENTION_LOOKBACK):index]
            previous_shares = [
                _number(raw.get((route.route_id, previous_dt), {}).get("route_count"))
                / market_counts[previous_dt]
                for previous_dt in previous_dates
                if market_counts[previous_dt] > 0
            ]
            share = route_count / market_count if market_count > 0 else 0.0
            share_surge = False
            if len(previous_dates) == REPORT_ATTENTION_LOOKBACK:
                share_mean = sum(previous_shares) / len(previous_shares)
                share_surge = bool(
                    route_count >= REPORT_ATTENTION_MIN_COUNT
                    and share >= REPORT_ATTENTION_MULTIPLE * share_mean
                )
            rows.append(
                {
                    "date": dt,
                    "route_id": route.route_id,
                    "route_count": route_count,
                    "market_count": market_count,
                    "share": share,
                    "absolute_surge": bool(aggregate.get("raw_surge", False)),
                    "share_surge": share_surge,
                    "surge_sectors": "|".join(sorted(set(aggregate.get("surge_sectors", [])))),
                }
            )
        route_days[route.route_id] = pd.DataFrame(rows)
    return route_days


def _independent_event_dates(frame: pd.DataFrame, column: str) -> set[pd.Timestamp]:
    ordered = frame.sort_values("date").reset_index(drop=True)
    selected: set[pd.Timestamp] = set()
    previous_event_position: int | None = None
    for position, row in ordered.iterrows():
        if not bool(row[column]):
            continue
        if previous_event_position is None or position > previous_event_position + 1:
            selected.add(pd.Timestamp(row["date"]))
        previous_event_position = position
    return selected


def _forward_returns(nav: pd.DataFrame, horizon: int) -> pd.Series:
    if nav.empty:
        return pd.Series(dtype=float)
    panel = nav.shift(-horizon) / nav - 1.0
    counts = panel.count(axis=1)
    target = panel.mean(axis=1, skipna=True)
    target[counts < min_forward_funds(nav.shape[1])] = np.nan
    return target.sort_index()


def _returns_for_dates(dates: list[pd.Timestamp], forward: pd.Series) -> list[tuple[pd.Timestamp, float]]:
    if forward.empty:
        return []
    calendar = pd.DatetimeIndex(forward.index).sort_values()
    values: list[tuple[pd.Timestamp, float]] = []
    for signal_date in dates:
        location = calendar.searchsorted(pd.Timestamp(signal_date), side="right")
        if location >= len(calendar):
            continue
        raw_value = forward.get(calendar[location], np.nan)
        try:
            value = float(raw_value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(value):
            values.append((pd.Timestamp(signal_date), value))
    return values


def _split(dt: pd.Timestamp) -> str:
    return "train" if dt < TEST_START else "test"


def _in_split(dt: pd.Timestamp, split: str) -> bool:
    return split == "full" or _split(dt) == split or str(dt.year) == split


def _stats(values: list[float]) -> tuple[float, float]:
    if not values:
        return np.nan, np.nan
    return float(np.mean(values)), float(np.mean(np.array(values) > 0.0))


def run_research(
    data_dir: Path = DATA_DIR,
    results_dir: Path = RESULTS_DIR,
    min_nav_rows: int = 250,
    start: pd.Timestamp | None = None,
    end: pd.Timestamp | None = None,
) -> dict[str, pd.DataFrame]:
    raw_start, raw_end = _raw_date_bounds(data_dir)
    start = start if start is not None else raw_start
    end = end if end is not None else raw_end
    route_days = _load_route_days(data_dir, start, end)
    pools, pool_rows, _ = select_theme_pools(data_dir / "historical" / "nav", data_dir, min_nav_rows)
    all_codes = pools.get("full_market_control", [])
    nav_wide = load_nav_wide(data_dir / "historical" / "nav", all_codes, min_nav_rows)

    detail_rows: list[dict[str, object]] = []
    summary_rows: list[dict[str, object]] = []
    for route in ROUTES:
        if route.route_id == "broad_index":
            continue
        daily = route_days.get(route.route_id, pd.DataFrame())
        if daily.empty:
            continue
        matched_codes = [code for code in pools.get(route.route_id, []) if code in nav_wide.columns]
        matched_nav = nav_wide[matched_codes]
        pool_size = len(matched_codes)
        for horizon in HORIZONS:
            forward = _forward_returns(matched_nav, horizon)
            for signal_type, flag in (
                ("absolute", "absolute_surge"),
                ("market_share", "share_surge"),
            ):
                independent_dates = _independent_event_dates(daily, flag)
                event_dates = sorted(independent_dates)
                ordinary_dates = sorted(
                    pd.Timestamp(row["date"])
                    for _, row in daily.iterrows()
                    if not bool(row[flag])
                )
                for split in ("full", "train", "test", "2023", "2024", "2025", "2026"):
                    split_events = [dt for dt in event_dates if _in_split(dt, split)]
                    split_ordinary = [dt for dt in ordinary_dates if _in_split(dt, split)]
                    split_raw_event_count = sum(
                        1 for _, row in daily.iterrows()
                        if bool(row[flag]) and _in_split(pd.Timestamp(row["date"]), split)
                    )
                    event_pairs = _returns_for_dates(split_events, forward)
                    ordinary_pairs = _returns_for_dates(split_ordinary, forward)
                    event_returns = [value for _, value in event_pairs]
                    ordinary_returns = [value for _, value in ordinary_pairs]
                    event_mean, event_win = _stats(event_returns)
                    ordinary_mean, ordinary_win = _stats(ordinary_returns)
                    summary_rows.append(
                        {
                            "route_id": route.route_id,
                            "route_label": route.route_label,
                            "signal_type": signal_type,
                            "horizon": horizon,
                            "split": split,
                            "pool_size": pool_size,
                            "raw_event_count": split_raw_event_count,
                            "independent_event_count": len(split_events),
                            "ordinary_count": len(ordinary_returns),
                            "event_forward_return": event_mean,
                            "ordinary_forward_return": ordinary_mean,
                            "excess_return": event_mean - ordinary_mean
                            if math.isfinite(event_mean) and math.isfinite(ordinary_mean)
                            else np.nan,
                            "event_win_rate": event_win,
                            "ordinary_win_rate": ordinary_win,
                            "status": "ok" if event_returns else "no_forward_returns",
                        }
                    )
                    for dt, value in event_pairs:
                        row = daily[daily["date"] == dt].iloc[0]
                        detail_rows.append(
                            {
                                "route_id": route.route_id,
                                "route_label": route.route_label,
                                "signal_type": signal_type,
                                "signal_date": dt.date().isoformat(),
                                "split": split,
                                "horizon": horizon,
                                "route_count": row["route_count"],
                                "market_count": row["market_count"],
                                "market_share": row["share"],
                                "surge_sectors": row["surge_sectors"],
                                "forward_return": value,
                                "pool_size": pool_size,
                            }
                        )

    summary = pd.DataFrame(summary_rows)
    detail = pd.DataFrame(detail_rows)
    if not summary.empty:
        results_dir.mkdir(parents=True, exist_ok=True)
        summary.to_csv(results_dir / "report_attention_surge_summary.csv", index=False, encoding="utf-8-sig")
        detail.to_csv(results_dir / "report_attention_surge_detail.csv", index=False, encoding="utf-8-sig")
        _write_report(results_dir / "report_attention_surge_report.md", summary, pool_rows, route_days, nav_wide)
    return {"summary": summary, "detail": detail, "pool_rows": pool_rows}


def _write_report(
    path: Path,
    summary: pd.DataFrame,
    pool_rows: pd.DataFrame,
    route_days: dict[str, pd.DataFrame],
    nav_wide: pd.DataFrame,
) -> None:
    rows = [
        "# 研报关注度激增研究",
        "",
        "研究用途：比较绝对数量激增和按全市场研报量归一化后的行业关注度激增，未接入生产交易逻辑。",
        "",
        "## 口径",
        "",
        f"- `report_attention_surge`：行业当日研报数不少于{REPORT_ATTENTION_MIN_COUNT}篇，且达到过去{REPORT_ATTENTION_LOOKBACK}个有研报日该行业日均数的{REPORT_ATTENTION_MULTIPLE:.0f}倍；窗口不足时不发信号。",
        "- `market_share`：将行业研报数除以当日全市场研报数后，使用相同的60日、2倍、5篇门槛。",
        "- 连续信号日合并为一个独立事件；样本日映射到信号日之后的第一个基金净值日，避免同日净值泄漏。",
        "- 收益为主题基金池等权平均未来5/10/20个净值交易日收益；同一主题基金池按现有份额类别去重规则筛选。",
        "- `train` 为2023-2024，`test` 为2025年至研究结束；另外输出2023/2024/2025/2026分年度结果，test用于观察样本外稳定性。",
        "",
        "## 基金池",
        "",
        "| route_id | pool_size |",
        "| --- | ---: |",
    ]
    if not pool_rows.empty:
        for _, row in pool_rows.iterrows():
            rows.append(f"| {row['route_id']} | {int(row['pool_size'])} |")
    rows.extend([
        "",
        f"有效基金净值列数：{nav_wide.shape[1]}；研究路由数：{sum(not frame.empty for frame in route_days.values())}。",
        "",
        "## 结果",
        "",
        "| route_id | signal_type | split | horizon | independent_events | ordinary_count | event_return | ordinary_return | excess_return | event_win_rate | status |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ])
    for _, row in summary.sort_values(["route_id", "signal_type", "split", "horizon"]).iterrows():
        def fmt(value: object) -> str:
            try:
                value = float(value)
            except (TypeError, ValueError):
                return ""
            return f"{value:.4%}" if math.isfinite(value) else ""

        rows.append(
            f"| {row['route_id']} | {row['signal_type']} | {row['split']} | {int(row['horizon'])} | "
            f"{int(row['independent_event_count'])} | {int(row['ordinary_count'])} | {fmt(row['event_forward_return'])} | "
            f"{fmt(row['ordinary_forward_return'])} | {fmt(row['excess_return'])} | {fmt(row['event_win_rate'])} | {row['status']} |"
        )
    rows.extend([
        "",
        "## 解释边界",
        "",
        "- 这是事件均值差异研究，不是已验证的交易信号；事件数量过少或test结果方向不稳定时不应接入生产。",
        "- 绝对数量和市场占比两个版本分别计算，不能把绝对数量激增的结果解释成独立于全市场研报供给的政策因果。",
    ])
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="研究研报关注度激增因子")
    parser.add_argument("--start", type=pd.Timestamp, default=None)
    parser.add_argument("--end", type=pd.Timestamp, default=None)
    parser.add_argument("--min-nav-rows", type=int, default=250)
    args = parser.parse_args()
    result = run_research(
        start=args.start.normalize() if args.start is not None else None,
        end=args.end.normalize() if args.end is not None else None,
        min_nav_rows=args.min_nav_rows,
    )
    summary = result["summary"]
    print(f"summary_rows={len(summary)} detail_rows={len(result['detail'])}")
    if not summary.empty:
        print(summary[summary["split"] == "test"].to_string(index=False))


if __name__ == "__main__":
    main()
