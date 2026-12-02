"""Evaluate zero-NLP earnings-forecast industry signals against ETF returns."""

from __future__ import annotations

import argparse
import json
import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA = ROOT / "data/research/earnings_forecast_2019_2026"
DEFAULT_REGISTRY = ROOT / "data/research/unified_etf_registry.json"
DEFAULT_PRICES = (
    ROOT / "data/research/etf_hfq_2019_2022/etf_hfq_close.csv",
    ROOT / "data/research/etf_hfq_2023_2026/etf_hfq_close.csv",
)
DEFAULT_OUTPUT = ROOT / "reports/laya_firsthand_step1"
POSITIVE_TYPES = {"预增", "略增", "扭亏", "续盈"}
NEGATIVE_TYPES = {"预减", "略减", "首亏", "续亏"}
SEGMENTS = {
    "2019-2022": ("2019-01-01", "2022-12-31"),
    "2023-2026": ("2023-01-01", "2026-12-31"),
    "全区间": ("2019-01-01", "2026-12-31"),
}


def load_price_panel(paths: Sequence[Path], codes: Sequence[str]) -> pd.DataFrame:
    frames = []
    for path in paths:
        frame = pd.read_csv(path, encoding="utf-8-sig")
        frame["date"] = pd.to_datetime(frame["date"], errors="raise")
        missing = set(codes) - set(frame.columns)
        if missing:
            raise ValueError(f"{path} is missing ETF columns: {sorted(missing)}")
        frames.append(frame[["date", *codes]])
    prices = pd.concat(frames, ignore_index=True)
    return (
        prices.sort_values("date")
        .drop_duplicates("date", keep="last")
        .reset_index(drop=True)
    )


def month_end_dates(prices: pd.DataFrame) -> list[pd.Timestamp]:
    months = prices["date"].dt.to_period("M")
    return sorted(prices.loc[prices.groupby(months)["date"].idxmax(), "date"])


def aggregate_industry_signal(
    forecasts: pd.DataFrame,
    mapping: pd.DataFrame,
    trading_day: pd.Timestamp,
    min_forecasts: int = 3,
    lookback_days: int = 90,
) -> pd.Series:
    announced = pd.to_datetime(forecasts["公告日期"], errors="coerce")
    lower = trading_day - pd.Timedelta(days=lookback_days)
    window = forecasts.loc[(announced > lower) & (announced <= trading_day)]
    joined = window.merge(
        mapping[["股票代码", "ETF代码"]].dropna().drop_duplicates("股票代码"),
        on="股票代码",
        how="inner",
    )
    if joined.empty:
        return pd.Series(dtype=float)
    joined = joined.assign(
        positive=joined["预告类型"].isin(POSITIVE_TYPES).astype(int),
        negative=joined["预告类型"].isin(NEGATIVE_TYPES).astype(int),
    )
    grouped = joined.groupby("ETF代码")[["positive", "negative"]].agg(["sum", "count"])
    if grouped.empty:
        return pd.Series(dtype=float)
    positive = grouped[("positive", "sum")]
    negative = grouped[("negative", "sum")]
    total = grouped[("positive", "count")]
    score = (positive - negative) / total
    score = score.where(total >= min_forecasts)
    return score.dropna()


def forward_returns(
    prices: pd.DataFrame,
    codes: Sequence[str],
    horizon: int,
) -> pd.DataFrame:
    closes = prices.set_index("date")[list(codes)].sort_index()
    return closes.shift(-horizon) / closes - 1


def rank_ic(signal: pd.Series, returns: pd.Series) -> float:
    aligned = pd.concat(
        [signal.rename("signal"), returns.rename("return")],
        axis=1,
        join="inner",
    ).dropna()
    if len(aligned) < 3:
        return float("nan")
    return float(
        aligned["signal"]
        .rank(method="average")
        .corr(aligned["return"].rank(method="average"))
    )


def summarize(values: pd.Series) -> dict[str, Any]:
    clean = values.dropna().astype(float)
    count = int(len(clean))
    mean_ic = float(clean.mean()) if count else None
    std = float(clean.std(ddof=1)) if count > 1 else None
    icir = mean_ic / std if mean_ic is not None and std and std > 0 else None
    return {
        "mean_ic": mean_ic,
        "icir": icir,
        "win_rate": float((clean > 0).mean()) if count else None,
        "ic_std": std,
        "date_count": count,
    }


def evaluate(
    forecasts: pd.DataFrame,
    mapping: pd.DataFrame,
    prices: pd.DataFrame,
    codes: Sequence[str],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    month_ends = month_end_dates(prices)
    monthly_rows = []
    for trading_day in month_ends:
        signal = aggregate_industry_signal(forecasts, mapping, trading_day)
        if signal.empty:
            continue
        row: dict[str, Any] = {"date": trading_day.date().isoformat()}
        for horizon in (20, 60):
            returns = forward_returns(prices, codes, horizon).loc[trading_day]
            row[f"rank_ic_{horizon}d"] = rank_ic(signal, returns)
        monthly_rows.append(row)

    monthly = pd.DataFrame(monthly_rows)
    if monthly.empty:
        raise ValueError("no month-end observations produced a valid industry signal")
    monthly["date"] = pd.to_datetime(monthly["date"])
    comparisons: dict[str, dict[str, Any]] = {}
    for segment, (start, end) in SEGMENTS.items():
        subset = monthly[
            (monthly["date"] >= pd.Timestamp(start))
            & (monthly["date"] <= pd.Timestamp(end))
        ]
        comparisons[segment] = {
            f"{horizon}d": summarize(subset[f"rank_ic_{horizon}d"])
            for horizon in (20, 60)
        }
    summary = {
        "schema": "laya-firsthand-step1-baseline-ic-v1",
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
        "method": {
            "announcement_window": "(T-90 calendar days, T]",
            "industry_metric": "(positive - negative) / total forecasts",
            "minimum_industry_forecasts": 3,
            "minimum_cross_section": 3,
            "rank_ic": "Spearman",
            "forward_return": "close(T+h) / close(T) - 1",
            "icir": "mean monthly rank IC / sample standard deviation",
        },
        "comparisons": comparisons,
    }
    return summary, monthly_rows


def render_markdown(summary: Mapping[str, Any], manifest: Mapping[str, Any]) -> str:
    def value(item: float | None) -> str:
        return "NA" if item is None else f"{item:+.4f}"

    lines = [
        "# Laya 一手数据 Step 1：行业净预喜率 Rank IC",
        "",
        "仅供离线研究；不构成投资建议、交易信号或 Gate 解锁依据。",
        "",
        f"- 预告记录：{manifest['forecast_rows']:,}",
        f"- 映射至 27 只 ETF 的记录覆盖率：{manifest['forecast_etf_mapping_coverage']:.2%}",
        "- 信号窗口：`(T - 90 个自然日, T]`，T 为每月末交易日。",
        "- 每个行业至少 3 条预告才参与横截面；有效行业少于 3 个时不计 IC。",
        "",
        "| 区间 | 20 日 Rank IC 均值 | 20 日 ICIR | 60 日 Rank IC 均值 | 60 日 ICIR |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for segment, rows in summary["comparisons"].items():
        twenty = rows["20d"]
        sixty = rows["60d"]
        lines.append(
            f"| {segment} | {value(twenty['mean_ic'])} "
            f"| {value(twenty['icir'])} | {value(sixty['mean_ic'])} "
            f"| {value(sixty['icir'])} |"
        )
    lines.extend(
        [
            "",
            "行业映射使用当前时点的东方财富行业分类；它能避免公告日穿越，",
            "但无法消除历史行业归属变化带来的回溯映射偏差。",
        ]
    )
    return "\n".join(lines) + "\n"


def _json_safe(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    return value


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA)
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    parser.add_argument("--prices", type=Path, nargs="+", default=DEFAULT_PRICES)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)

    forecasts = pd.read_csv(
        args.data_dir / "earnings_forecast.csv",
        dtype={"股票代码": str},
        encoding="utf-8-sig",
    )
    mapping = pd.read_csv(
        args.data_dir / "all_a_share_industry_mapping.csv",
        dtype={"股票代码": str, "ETF代码": str},
        encoding="utf-8-sig",
    )
    manifest = json.loads((args.data_dir / "manifest.json").read_text(encoding="utf-8"))
    registry = json.loads(args.registry.read_text(encoding="utf-8-sig"))["etfs"]
    codes = [str(row["etf_code"]) for row in registry]
    prices = load_price_panel(args.prices, codes)
    summary, monthly = evaluate(forecasts, mapping, prices, codes)
    summary["start_date"] = prices["date"].min().date().isoformat()
    summary["end_date"] = prices["date"].max().date().isoformat()
    summary["etf_count"] = len(codes)
    summary["monthly_ic"] = monthly

    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "summary.json").write_text(
        json.dumps(_json_safe(summary), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (args.output_dir / "summary.md").write_text(
        render_markdown(summary, manifest),
        encoding="utf-8",
    )
    print(json.dumps(summary["comparisons"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
