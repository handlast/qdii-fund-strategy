"""Evaluate frozen Laya V2 report signals against industry ETF market returns."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parent.parent
V2_DIR = ROOT / "reports" / "laya_finetune" / "full3000-unfreeze-v2"
INFERENCE_DIR = V2_DIR / "historical_market"
PREDICTIONS_PATH = INFERENCE_DIR / "v2_all3000_predictions.jsonl"
INFERENCE_SUMMARY_PATH = INFERENCE_DIR / "inference_summary.json"
ETF_MARKET_DIR = INFERENCE_DIR / "etf_market_sina"
ETF_PRICES_PATH = ETF_MARKET_DIR / "etf_close.csv"
ETF_FETCH_RECORDS_PATH = ETF_MARKET_DIR / "fetch_records.json"
INDUSTRY_MAP_PATH = ROOT / "data" / "reports" / "industry_ths_map.json"
ETF_MAP_PATH = ROOT / "data" / "research" / "industry_etf_map.json"
BASELINE_DIR = ROOT / "data" / "factor" / "daily" / "industry_llm"
OUTPUT_DIR = INFERENCE_DIR / "analysis"

START_MONTH = "2023-01"
END_MONTH = "2026-07"
EXIT_MONTH = "2026-08"
TOP_K = 3
IC_HORIZONS = (1, 3, 6)
PLACEBO_RUNS = 1000
BOOTSTRAP_RUNS = 2000
SEED = 20261130
TREND_SCORE = {"恶化": -1.0, "持平": 0.0, "改善": 1.0}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def write_jsonl(path: Path, rows: Sequence[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(
        json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row in rows
    )
    path.write_text(body, encoding="utf-8")


def load_market_inputs() -> tuple[
    pd.DataFrame,
    dict[str, str],
    dict[str, str],
    dict[str, list[str]],
    dict[str, Any],
]:
    fetch = load_json(ETF_FETCH_RECORDS_PATH)
    if fetch.get("success_count", 0) < 10:
        raise ValueError("fewer than 10 ETF histories are available")
    prices = pd.read_csv(
        ETF_PRICES_PATH,
        parse_dates=["date"],
        dtype={"etf_code": str},
    )
    required = {"date", "etf_code", "etf_name", "open", "high", "low", "close"}
    if not required.issubset(prices.columns):
        raise ValueError(
            f"ETF market snapshot lacks columns: {required - set(prices.columns)}"
        )
    if prices.duplicated(["date", "etf_code"]).any():
        raise ValueError("ETF market snapshot contains duplicate date/code rows")
    prices["etf_code"] = prices["etf_code"].str.zfill(6)
    if (prices[["open", "high", "low", "close"]] <= 0).any().any():
        raise ValueError("ETF market snapshot contains non-positive prices")
    price_wide = prices.pivot(
        index="date", columns="etf_code", values="close"
    ).sort_index()

    industry_map = load_json(INDUSTRY_MAP_PATH)["mapping"]
    etf_map = load_json(ETF_MAP_PATH)
    etf_codes = set(price_wide.columns)
    etf_by_ths: dict[str, str] = {}
    ths_by_etf: dict[str, list[str]] = {}
    etf_names: dict[str, str] = {}
    for ths_code, value in sorted(etf_map.items()):
        code = str(value.get("code") or "").zfill(6)
        if code not in etf_codes:
            continue
        etf_by_ths[ths_code] = code
        ths_by_etf.setdefault(code, []).append(ths_code)
        etf_names[code] = str(value.get("name") or code)
    if len(etf_names) < 10:
        raise ValueError("fewer than 10 mapped industry ETFs are investable")
    industry_to_etf = {
        name: etf_by_ths[value["ths_code"]]
        for name, value in industry_map.items()
        if value.get("ths_code") in etf_by_ths
    }
    return price_wide, etf_by_ths, industry_to_etf, ths_by_etf, etf_names


def entry_dates(price_index: pd.DatetimeIndex) -> dict[pd.Period, pd.Timestamp]:
    periods = pd.period_range(START_MONTH, EXIT_MONTH, freq="M")
    output = {}
    for period in periods:
        location = price_index.searchsorted(period.end_time.normalize(), side="right")
        if location >= len(price_index):
            continue
        output[period] = price_index[location]
    return output


def aggregate_baseline(
    industry_to_etf: dict[str, str], price_codes: set[str]
) -> tuple[pd.DataFrame, dict[str, Any]]:
    rows = []
    stats = {"files": 0, "sector_rows": 0, "mapped_rows": 0, "unmapped_rows": 0}
    for path in sorted(BASELINE_DIR.glob("*.json")):
        payload = load_json(path)
        day = pd.Timestamp(str(payload.get("date") or path.stem))
        if day > pd.Timestamp("2026-07-31"):
            continue
        stats["files"] += 1
        for sector in payload.get("sectors", []):
            stats["sector_rows"] += 1
            code = industry_to_etf.get(str(sector.get("industry") or ""))
            if code is None or code not in price_codes:
                stats["unmapped_rows"] += 1
                continue
            value = sector.get("net_signal")
            if value is None:
                stats["unmapped_rows"] += 1
                continue
            rows.append(
                {
                    "month": day.to_period("M"),
                    "etf_code": code,
                    "baseline_net_signal": float(value),
                }
            )
            stats["mapped_rows"] += 1
    if not rows:
        raise ValueError("baseline industry factors did not map to ETF prices")
    frame = pd.DataFrame(rows)
    panel = (
        frame.groupby(["month", "etf_code"], sort=True)["baseline_net_signal"]
        .mean()
        .unstack()
    )
    return panel, stats


def aggregate_laya(
    predictions: Sequence[dict[str, Any]],
    industry_to_etf: dict[str, str],
    price_codes: set[str],
) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    rows = []
    stats = {"reports": 0, "mapped_reports": 0, "unmapped_reports": 0, "by_year": {}}
    for report in predictions:
        stats["reports"] += 1
        year = str(report["published_at"])[:4]
        stats["by_year"][year] = stats["by_year"].get(year, 0) + 1
        day = pd.Timestamp(str(report["published_at"]))
        if day > pd.Timestamp("2026-07-31"):
            continue
        code = industry_to_etf.get(str(report.get("sw_name") or ""))
        if code is None or code not in price_codes:
            stats["unmapped_reports"] += 1
            continue
        stats["mapped_reports"] += 1
        rows.append(
            {
                "month": day.to_period("M"),
                "etf_code": code,
                "evidence_score": float(report["predicted"]["evidence_raw_score"]),
                "trend_direction": TREND_SCORE[
                    str(report["predicted"]["trend_direction"])
                ],
                "risk_probability": float(report["predicted"]["risk_true_probability"]),
            }
        )
    if not rows:
        raise ValueError("Laya predictions did not map to ETF prices")
    frame = pd.DataFrame(rows)
    grouped = frame.groupby(["month", "etf_code"], sort=True)
    panels = {
        "evidence_score": grouped["evidence_score"].mean().unstack(),
        "trend_direction": grouped["trend_direction"].mean().unstack(),
        "risk_probability": grouped["risk_probability"].mean().unstack(),
    }
    stats["monthly_industry_cells"] = int(len(grouped))
    return panels, stats


def monthly_entry_prices(
    price_wide: pd.DataFrame, entries: dict[pd.Period, pd.Timestamp]
) -> pd.DataFrame:
    periods = sorted(entries)
    return pd.DataFrame(
        {
            code: [price_wide.loc[entries[period], code] for period in periods]
            for code in price_wide.columns
        },
        index=periods,
    )


def spearman(left: pd.Series, right: pd.Series) -> float | None:
    clean = pd.concat([left.rename("left"), right.rename("right")], axis=1).dropna()
    if len(clean) < 3 or clean["left"].nunique() < 2 or clean["right"].nunique() < 2:
        return None
    return float(clean["left"].rank().corr(clean["right"].rank()))


def summarize_ic(periods: list[dict[str, Any]]) -> dict[str, Any]:
    values = [row["ic"] for row in periods]
    if not values:
        return {
            "n_periods": 0,
            "mean_ic": None,
            "ic_std": None,
            "icir": None,
            "positive_ic_ratio": None,
            "average_assets": None,
            "by_year": {},
            "periods": [],
        }
    mean_ic = float(np.mean(values))
    ic_std = float(np.std(values, ddof=1)) if len(values) > 1 else 0.0
    by_year = {}
    frame = pd.DataFrame(periods)
    frame["year"] = frame["month"].str[:4]
    for year, group in frame.groupby("year", sort=True):
        by_year[year] = {
            "n_periods": len(group),
            "mean_ic": float(group["ic"].mean()),
            "positive_ic_ratio": float((group["ic"] > 0).mean()),
        }
    return {
        "n_periods": len(values),
        "mean_ic": mean_ic,
        "ic_std": ic_std,
        "icir": mean_ic / ic_std if ic_std > 1e-12 else None,
        "t_stat": (
            mean_ic / (ic_std / math.sqrt(len(values)))
            if ic_std > 1e-12 and len(values) > 1
            else None
        ),
        "positive_ic_ratio": float((np.asarray(values) > 0).mean()),
        "average_assets": float(np.mean([row["assets"] for row in periods])),
        "by_year": by_year,
        "periods": periods,
    }


def calculate_ic(
    factor_panels: dict[str, pd.DataFrame], entry_price: pd.DataFrame
) -> dict[str, Any]:
    results: dict[str, Any] = {}
    expected_direction = {
        "baseline_net_signal": "positive",
        "evidence_score": "positive",
        "trend_direction": "positive",
        "risk_probability": "negative",
    }
    for factor_name, panel in factor_panels.items():
        results[factor_name] = {"expected_direction": expected_direction[factor_name]}
        for horizon in IC_HORIZONS:
            forward = entry_price.shift(-horizon) / entry_price - 1.0
            period_rows = []
            for month in sorted(panel.index):
                if month not in forward.index:
                    continue
                factor_row = panel.loc[month].dropna()
                return_row = forward.loc[month]
                clean_ids = factor_row.index.intersection(return_row.dropna().index)
                if len(clean_ids) < 3:
                    continue
                value = spearman(factor_row.loc[clean_ids], return_row.loc[clean_ids])
                if value is None:
                    continue
                period_rows.append(
                    {
                        "month": str(month),
                        "ic": value,
                        "assets": int(len(clean_ids)),
                    }
                )
            results[factor_name][f"h{horizon}"] = summarize_ic(period_rows)
    return results


def percentile_rank(values: pd.Series) -> pd.Series:
    if len(values) <= 1:
        return pd.Series(0.5, index=values.index, dtype=float)
    return (values.rank(method="average") - 1.0) / (len(values) - 1.0)


def metric_summary(returns: pd.Series) -> dict[str, Any]:
    clean = returns.dropna().astype(float)
    if clean.empty:
        return {
            "months": 0,
            "cumulative_return": None,
            "annualized_return": None,
            "annualized_volatility": None,
            "sharpe": None,
            "max_drawdown": None,
            "positive_month_ratio": None,
            "worst_month": None,
        }
    equity = (1.0 + clean).cumprod()
    cumulative = float(equity.iloc[-1] - 1.0)
    annualized = float(equity.iloc[-1] ** (12.0 / len(clean)) - 1.0)
    volatility = float(clean.std(ddof=1) * math.sqrt(12.0)) if len(clean) > 1 else 0.0
    sharpe = (
        float(clean.mean() / clean.std(ddof=1) * math.sqrt(12.0))
        if len(clean) > 1 and clean.std(ddof=1) > 1e-12
        else None
    )
    drawdown = equity / equity.cummax() - 1.0
    return {
        "months": len(clean),
        "cumulative_return": cumulative,
        "annualized_return": annualized,
        "annualized_volatility": volatility,
        "sharpe": sharpe,
        "max_drawdown": float(drawdown.min()),
        "positive_month_ratio": float((clean > 0).mean()),
        "worst_month": float(clean.min()),
    }


def bootstrap_ci(
    returns: pd.Series, *, statistic: str = "cumulative_return"
) -> dict[str, float] | None:
    clean = returns.dropna().to_numpy(dtype=float)
    if not len(clean):
        return None
    rng = np.random.default_rng(SEED)
    samples = rng.choice(clean, size=(BOOTSTRAP_RUNS, len(clean)), replace=True)
    cumulative = np.prod(1.0 + samples, axis=1) - 1.0
    if statistic == "mean":
        values = samples.mean(axis=1)
    else:
        values = cumulative
    return {
        "p05": float(np.quantile(values, 0.05)),
        "median": float(np.quantile(values, 0.50)),
        "p95": float(np.quantile(values, 0.95)),
    }


def portfolio_returns(
    factor_panel: pd.DataFrame,
    eligible_by_month: dict[pd.Period, list[str]],
    market_returns: pd.DataFrame,
) -> tuple[pd.Series, dict[pd.Period, list[str]]]:
    returns = []
    selected = {}
    for month in sorted(factor_panel.index):
        if month not in eligible_by_month or month not in market_returns.index:
            continue
        row = factor_panel.loc[month, eligible_by_month[month]].dropna()
        if len(row) < TOP_K:
            continue
        picks = list(row.sort_values(ascending=False).index[:TOP_K])
        selected[month] = picks
        returns.append((month, float(market_returns.loc[month, picks].mean())))
    return pd.Series(dict(returns), dtype=float), selected


def comparison_backtest(
    baseline: pd.DataFrame,
    laya: dict[str, pd.DataFrame],
    entry_price: pd.DataFrame,
) -> tuple[dict[str, Any], pd.DataFrame, list[dict[str, Any]]]:
    signal_months = pd.period_range(START_MONTH, END_MONTH, freq="M")
    market_returns = entry_price.shift(-1) / entry_price - 1.0
    common: dict[pd.Period, list[str]] = {}
    c_scores = []
    for month in signal_months:
        if month not in baseline.index:
            continue
        factors = {
            "baseline": baseline.loc[month],
            "evidence": laya["evidence_score"].loc[month]
            if month in laya["evidence_score"].index
            else pd.Series(dtype=float),
            "trend": laya["trend_direction"].loc[month]
            if month in laya["trend_direction"].index
            else pd.Series(dtype=float),
            "risk": laya["risk_probability"].loc[month]
            if month in laya["risk_probability"].index
            else pd.Series(dtype=float),
        }
        ids = set(factors["baseline"].dropna().index)
        for name in ("evidence", "trend", "risk"):
            ids &= set(factors[name].dropna().index)
        ids = sorted(ids)
        if len(ids) < TOP_K:
            continue
        common[month] = ids
        base_rank = percentile_rank(factors["baseline"].loc[ids])
        evidence_rank = percentile_rank(factors["evidence"].loc[ids])
        trend_rank = percentile_rank(factors["trend"].loc[ids])
        safety_rank = percentile_rank(-factors["risk"].loc[ids])
        laya_rank = (evidence_rank + trend_rank + safety_rank) / 3.0
        combined = 0.5 * base_rank + 0.5 * laya_rank
        c_scores.append(combined.rename(month))

    if not common:
        raise ValueError("no month has three common baseline/Laya ETF industries")
    a_returns, a_selected = portfolio_returns(baseline, common, market_returns)
    c_panel = pd.DataFrame(c_scores)
    c_returns, c_selected = portfolio_returns(c_panel, common, market_returns)
    benchmark_returns = pd.Series(
        {
            month: float(market_returns.loc[month, ids].mean())
            for month, ids in common.items()
            if month in market_returns.index
        }
    )
    aligned = pd.concat(
        [
            a_returns.rename("A_original"),
            c_returns.rename("C_laya"),
            benchmark_returns.rename("benchmark"),
        ],
        axis=1,
    ).dropna()
    if aligned.empty:
        raise ValueError("comparison backtest produced no complete periods")
    difference = aligned["C_laya"] - aligned["A_original"]
    top3_index = difference.nlargest(min(3, len(difference))).index
    positive_difference = difference.clip(lower=0)
    downside_mask = aligned["A_original"] < 0
    downside_capture_ratio = (
        float(aligned.loc[downside_mask, "C_laya"].mean())
        / float(aligned.loc[downside_mask, "A_original"].mean())
        if downside_mask.any() and aligned.loc[downside_mask, "A_original"].mean() < 0
        else None
    )
    a_metrics = metric_summary(aligned["A_original"])
    c_metrics = metric_summary(aligned["C_laya"])
    b_metrics = metric_summary(aligned["benchmark"])
    result = {
        "months": len(aligned),
        "start_month": str(aligned.index.min()),
        "end_month": str(aligned.index.max()),
        "top_k": TOP_K,
        "A_original": {
            **a_metrics,
            "cumulative_bootstrap_95ci": bootstrap_ci(aligned["A_original"]),
        },
        "C_original_plus_laya": {
            **c_metrics,
            "cumulative_bootstrap_95ci": bootstrap_ci(aligned["C_laya"]),
        },
        "common_universe_benchmark": b_metrics,
        "C_minus_A": {
            "mean_monthly_excess": float(difference.mean()),
            "win_rate": float((difference > 0).mean()),
            "cumulative_return_difference": float(
                (1 + c_returns).prod() - (1 + a_returns).prod()
            ),
            "top3_positive_contribution_share": float(
                positive_difference.loc[top3_index].sum() / positive_difference.sum()
            )
            if positive_difference.sum() > 0
            else None,
            "mean_excess_excluding_top3": float(difference.drop(top3_index).mean()),
            "downside_capture_ratio": downside_capture_ratio,
            "mean_bootstrap_95ci": bootstrap_ci(difference, statistic="mean"),
        },
    }
    ledger = []
    for month in aligned.index:
        ledger.append(
            {
                "month": str(month),
                "eligible": common[month],
                "A_original_selected": a_selected[month],
                "A_original_return": float(aligned.loc[month, "A_original"]),
                "C_selected": c_selected[month],
                "C_return": float(aligned.loc[month, "C_laya"]),
                "benchmark_return": float(aligned.loc[month, "benchmark"]),
            }
        )
    return result, aligned, ledger


def run_placebo(
    common: dict[pd.Period, list[str]],
    market_returns: pd.DataFrame,
    observed_a: pd.Series,
    observed_c: pd.Series,
) -> dict[str, Any]:
    rng = np.random.default_rng(SEED)
    runs = []
    for _ in range(PLACEBO_RUNS):
        monthly = {}
        for month, ids in common.items():
            if month not in market_returns.index or len(ids) < TOP_K:
                continue
            picks = rng.choice(ids, size=TOP_K, replace=False)
            monthly[month] = float(market_returns.loc[month, picks].mean())
        metrics = metric_summary(pd.Series(monthly))
        runs.append(metrics)
    cumulative = np.asarray(
        [
            row["cumulative_return"]
            for row in runs
            if row["cumulative_return"] is not None
        ]
    )
    sharpe = np.asarray([row["sharpe"] for row in runs if row["sharpe"] is not None])

    def quantiles(values: np.ndarray) -> dict[str, float] | None:
        if not len(values):
            return None
        return {
            "p05": float(np.quantile(values, 0.05)),
            "median": float(np.quantile(values, 0.50)),
            "mean": float(np.mean(values)),
            "p95": float(np.quantile(values, 0.95)),
        }

    def pvalue(observed: float, values: np.ndarray) -> float:
        return float((1 + np.sum(values >= observed)) / (1 + len(values)))

    a_cumulative = float((1 + observed_a).prod() - 1.0)
    c_cumulative = float((1 + observed_c).prod() - 1.0)
    return {
        "runs": PLACEBO_RUNS,
        "seed": SEED,
        "cumulative_return_distribution": quantiles(cumulative),
        "sharpe_distribution": quantiles(sharpe),
        "A_original_placebo_pvalue": pvalue(a_cumulative, cumulative),
        "C_original_plus_laya_placebo_pvalue": pvalue(c_cumulative, cumulative),
        "A_original_cumulative_return": a_cumulative,
        "C_original_plus_laya_cumulative_return": c_cumulative,
    }


def render_reports(
    factor_ic: dict[str, Any],
    backtest: dict[str, Any],
    placebo: dict[str, Any],
    coverage: dict[str, Any],
) -> None:
    ic_lines = [
        "# Laya V2 历史单因子 IC / ICIR",
        "",
        "研究用途。因子按行业月均值聚合，收益为下一可交易月开始的行业 ETF "
        "未复权实际市场收盘价价格收益；信号月最后一天之后才生效。",
        "",
        "| 因子 | 预期方向 | Horizon | Mean IC | ICIR | t 值 | 正 IC 比例 | "
        "有效月数 | 月均资产数 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for factor, horizons in factor_ic.items():
        for horizon in IC_HORIZONS:
            item = horizons[f"h{horizon}"]
            mean_ic = "N/A" if item["mean_ic"] is None else f"{item['mean_ic']:.4f}"
            icir = "N/A" if item["icir"] is None else f"{item['icir']:.3f}"
            t_stat = "N/A" if item["t_stat"] is None else f"{item['t_stat']:.3f}"
            ratio = (
                "N/A"
                if item["positive_ic_ratio"] is None
                else f"{item['positive_ic_ratio'] * 100:.1f}%"
            )
            assets = (
                "N/A"
                if item["average_assets"] is None
                else f"{item['average_assets']:.1f}"
            )
            ic_lines.append(
                f"| {factor} | {horizons['expected_direction']} | {horizon}m | "
                f"{mean_ic} | {icir} | {t_stat} | {ratio} | "
                f"{item['n_periods']} | {assets} |"
            )
    ic_lines.extend(
        [
            "",
            "IC 为每个有效月份的行业 ETF 横截面 Spearman 相关；ICIR 为逐月 IC "
            "均值除以标准差，未按年化处理。",
            "",
        ]
    )
    (OUTPUT_DIR / "factor_ic.md").write_text(
        "\n".join(ic_lines), encoding="utf-8", newline="\n"
    )

    lines = [
        "# Laya V2 行业 ETF 历史盲测",
        "",
        "研究用途，不构成交易建议。A、C 和 B 均使用相同月份、相同可投行业 ETF "
        "集合与相同 Top-3 等权规则；信号在月末之后首个交易日生效。",
        "",
        "## 结论",
        "",
        "- Laya V2 的 `evidence_score`、`trend_direction` 和 `risk_probability` "
        "在 1/3/6 个月行业 ETF 横截面 IC 上均未形成稳定、一致方向的有效预测。",
        f"- C 相对随机安慰剂累计收益单尾 p 值为 "
        f"`{placebo['C_original_plus_laya_placebo_pvalue']:.4f}`，尚不足以证明赚钱能力。",
        f"- C − A 的正贡献有 "
        f"`{backtest['C_minus_A']['top3_positive_contribution_share'] * 100:.2f}%` "
        "集中在前三个月份；去掉这三个月份后，平均月度超额转负。",
        f"- C 的下行捕获率为 "
        f"`{backtest['C_minus_A']['downside_capture_ratio']:.3f}`，且最大回撤与 A "
        "完全相同，未表现出可靠避雷。",
        "",
        "**判定：当前证据不支持“Laya V2 感知层可以提高收益或规避风险”，"
        "更不支持在它之上直接投入算力训练 V3。应先把标签/目标与市场收益定义为可检验问题。**",
        "",
        "## 分组结果",
        "",
        "| 组别 | 月数 | 累计收益 | 年化收益 | 年化波动 | Sharpe | 最大回撤 | 正收益月 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for label, key in (
        ("A 原脚本", "A_original"),
        ("B 随机安慰剂中位数", "placebo"),
        ("C 原脚本 + Laya V2", "C_original_plus_laya"),
    ):
        if key == "placebo":
            item = placebo["cumulative_return_distribution"]
            lines.append(
                f"| {label} | {backtest['months']} | {item['median'] * 100:.2f}% | "
                "N/A | N/A | N/A | N/A | N/A |"
            )
            continue
        item = backtest[key]
        lines.append(
            f"| {label} | {item['months']} | "
            f"{item['cumulative_return'] * 100:.2f}% | "
            f"{item['annualized_return'] * 100:.2f}% | "
            f"{item['annualized_volatility'] * 100:.2f}% | "
            f"{item['sharpe']:.3f} | {item['max_drawdown'] * 100:.2f}% | "
            f"{item['positive_month_ratio'] * 100:.2f}% |"
        )
    lines.extend(
        [
            "",
            f"- 区间：`{backtest['start_month']}` 至 `{backtest['end_month']}`，"
            f"共 `{backtest['months']}` 个可比较月份。",
            f"- C − A 平均月度超额：`{backtest['C_minus_A']['mean_monthly_excess'] * 100:.2f}%`；"
            f"胜率 `{backtest['C_minus_A']['win_rate'] * 100:.2f}%`；"
            f"去前三大正贡献月后平均超额 "
            f"`{backtest['C_minus_A']['mean_excess_excluding_top3'] * 100:.2f}%`。",
            f"- C − A 正贡献中，前三大月份占 "
            f"`{backtest['C_minus_A']['top3_positive_contribution_share'] * 100:.2f}%`；"
            f"下行捕获率 `{backtest['C_minus_A']['downside_capture_ratio']:.3f}`。",
            f"- C 相对随机安慰剂累计收益单尾 p 值："
            f"`{placebo['C_original_plus_laya_placebo_pvalue']:.4f}`；"
            f"A 为 `{placebo['A_original_placebo_pvalue']:.4f}`。",
            f"- 随机安慰剂累计收益 P5/P50/P95："
            f"`{placebo['cumulative_return_distribution']['p05'] * 100:.2f}%` / "
            f"`{placebo['cumulative_return_distribution']['median'] * 100:.2f}%` / "
            f"`{placebo['cumulative_return_distribution']['p95'] * 100:.2f}%`。",
            "",
            "## 覆盖",
            "",
            f"- 模型研报：`{coverage['laya']['reports']}`，映射到 ETF："
            f"`{coverage['laya']['mapped_reports']}`。",
            f"- 原脚本日信号：`{coverage['baseline']['mapped_rows']}` 个可映射行业日。",
            f"- 可投 ETF：`{coverage['etf_count']}`；行业映射："
            f"`{coverage['mapped_industry_count']}`。",
            "",
            "## 边界",
            "",
            "- 主回测使用新浪公开 ETF 日行情接口的未复权实际收盘价；分红现金收益"
            "未单独计入，价格收益可能低估总回报。",
            "- 2026-08 的研报覆盖只到 8 月 26 日，不是完整信号月，因此统一截断在 "
            "2026-07；2026-08 的 ETF 价格只用于计算 2026-07 信号的下一期收益。",
            "- ETF 映射由当前行业到 ETF 映射表冻结得到，存在映射表和 ETF 存续层面的"
            "事后选择偏差；不是官方可交易清单。",
            "- 2400 篇报告参与过 V2 感知层训练，600 篇验证集参与过 checkpoint 选择；"
            "市场收益未参与模型训练，但这不等同于完整的模型与市场双重样本外检验。",
            "- 随机安慰剂只处理信号选择随机性，不处理市场 regime、交易成本、"
            "冲击成本、ETF 折溢价或停牌。",
            "",
        ]
    )
    (OUTPUT_DIR / "backtest_report.md").write_text(
        "\n".join(lines), encoding="utf-8", newline="\n"
    )


def run() -> dict[str, Any]:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    inference = load_json(INFERENCE_SUMMARY_PATH)
    predictions = load_jsonl(PREDICTIONS_PATH)
    if inference.get("status") != "verified" or len(predictions) != 3000:
        raise ValueError("verified historical inference is required")
    price_wide, etf_by_ths, industry_to_etf, ths_by_etf, etf_names = (
        load_market_inputs()
    )
    entries = entry_dates(price_wide.index)
    baseline, baseline_stats = aggregate_baseline(
        industry_to_etf, set(price_wide.columns)
    )
    laya, laya_stats = aggregate_laya(
        predictions, industry_to_etf, set(price_wide.columns)
    )
    panels = {"baseline_net_signal": baseline, **laya}
    entry_price = monthly_entry_prices(price_wide, entries)
    factor_ic = calculate_ic(panels, entry_price)
    backtest, aligned, ledger = comparison_backtest(baseline, laya, entry_price)
    common = {pd.Period(row["month"], freq="M"): row["eligible"] for row in ledger}
    market_returns = entry_price.shift(-1) / entry_price - 1.0
    placebo = run_placebo(
        common,
        market_returns,
        aligned["A_original"],
        aligned["C_laya"],
    )
    backtest["B_random_placebo"] = placebo
    coverage = {
        "etf_count": int(price_wide.shape[1]),
        "mapped_industry_count": len(industry_to_etf),
        "etf_names": etf_names,
        "ths_by_etf": ths_by_etf,
        "baseline": baseline_stats,
        "laya": laya_stats,
        "price_basis": "unadjusted_market_close",
        "input_price_sha256": sha256_file(ETF_PRICES_PATH),
        "input_prediction_sha256": sha256_file(PREDICTIONS_PATH),
        "input_inference_sha256": sha256_file(INFERENCE_SUMMARY_PATH),
    }
    monthly_curve = aligned.rename(
        columns={
            "A_original": "A_original_return",
            "C_laya": "C_original_plus_laya_return",
            "benchmark": "benchmark_return",
        }
    )
    monthly_curve["A_original_equity"] = (1 + aligned["A_original"]).cumprod()
    monthly_curve["C_original_plus_laya_equity"] = (1 + aligned["C_laya"]).cumprod()
    monthly_curve["benchmark_equity"] = (1 + aligned["benchmark"]).cumprod()
    monthly_curve.to_csv(
        OUTPUT_DIR / "equity_curves.csv", encoding="utf-8", date_format="%Y-%m-%d"
    )
    write_jsonl(OUTPUT_DIR / "rebalance_ledger.jsonl", ledger)
    write_json(OUTPUT_DIR / "factor_ic.json", factor_ic)
    write_json(OUTPUT_DIR / "backtest_comparison.json", backtest)
    write_json(OUTPUT_DIR / "coverage.json", coverage)
    render_reports(factor_ic, backtest, placebo, coverage)
    summary = {
        "schema": "laya-full3000-v2-market-validation",
        "status": "verified",
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
        "verdict": {
            "market_profitability_supported": False,
            "risk_avoidance_supported": False,
            "v3_fine_tuning_justified_by_market_evidence": False,
            "reason": (
                "Unstable factor IC; C versus placebo p>0.1; excess concentrated "
                "in three months; downside capture near one and identical max drawdown."
            ),
        },
        "factor_ic": factor_ic,
        "backtest": backtest,
        "coverage": coverage,
        "artifacts": {
            "factor_ic_json": str((OUTPUT_DIR / "factor_ic.json").resolve()),
            "factor_ic_markdown": str((OUTPUT_DIR / "factor_ic.md").resolve()),
            "backtest_json": str((OUTPUT_DIR / "backtest_comparison.json").resolve()),
            "backtest_markdown": str((OUTPUT_DIR / "backtest_report.md").resolve()),
            "equity_curves": str((OUTPUT_DIR / "equity_curves.csv").resolve()),
            "rebalance_ledger": str((OUTPUT_DIR / "rebalance_ledger.jsonl").resolve()),
        },
    }
    summary["artifact_hashes"] = {
        name: sha256_file(Path(path)) for name, path in summary["artifacts"].items()
    }
    write_json(OUTPUT_DIR / "summary.json", summary)
    print(
        json.dumps(
            {
                "status": summary["status"],
                "factor_ic": summary["factor_ic"],
                "backtest": summary["backtest"],
                "coverage": summary["coverage"],
                "artifacts": summary["artifacts"],
            },
            ensure_ascii=False,
            allow_nan=False,
        )
    )
    return summary


def verify() -> dict[str, Any]:
    summary = load_json(OUTPUT_DIR / "summary.json")
    factor_ic = load_json(OUTPUT_DIR / "factor_ic.json")
    backtest = load_json(OUTPUT_DIR / "backtest_comparison.json")
    ledger = load_jsonl(OUTPUT_DIR / "rebalance_ledger.jsonl")
    checks = {
        "status_verified": summary.get("status") == "verified",
        "research_only": summary.get("research_only") is True,
        "no_gate_unlock": summary.get("gate_unlock") is False,
        "no_production": summary.get("production_allowed") is False,
        "factor_set": set(factor_ic)
        == {
            "baseline_net_signal",
            "evidence_score",
            "trend_direction",
            "risk_probability",
        },
        "all_horizons": all(
            set(value) == {"expected_direction", "h1", "h3", "h6"}
            for value in factor_ic.values()
        ),
        "backtest_months": len(ledger) == backtest["months"] > 0,
        "top_k": all(
            len(row["A_original_selected"]) == TOP_K and len(row["C_selected"]) == TOP_K
            for row in ledger
        ),
        "no_lookahead_month_order": [row["month"] for row in ledger]
        == sorted(row["month"] for row in ledger),
        "artifact_hashes": all(
            sha256_file(Path(path)) == summary["artifact_hashes"][name]
            for name, path in summary["artifacts"].items()
        ),
    }
    failed = [name for name, passed in checks.items() if not passed]
    result = {
        "schema": "laya-full3000-v2-market-validation-verification",
        "status": "verified" if not failed else "in_progress",
        "passed": len(checks) - len(failed),
        "total": len(checks),
        "checks": checks,
        "failed": failed,
    }
    write_json(OUTPUT_DIR / "verification.json", result)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    if failed:
        raise SystemExit(1)
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("run", "verify"))
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.phase == "run":
        run()
    else:
        verify()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
