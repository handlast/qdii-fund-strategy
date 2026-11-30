"""Research-only policy/industry return validation.

This module deliberately keeps the result outside ``results/**`` by default.
It validates industry factor *portfolio returns* on local industry-index data
and audits whether the local policy candidates are mature enough for the same
test.  It does not register factors, alter a Gate, or use the network.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.industry_factor_check import market_factors, rank_combo  # noqa: E402
from scripts.industry_factor_llm_check import llm_factors_wide  # noqa: E402
from scripts.industry_factor_mine import load_returns  # noqa: E402
from scripts.research_industry_factor_mine2 import (  # noqa: E402
    rank_combo as rank_combo_roll,
)
from scripts.research_industry_rotation import rebalance_dates  # noqa: E402

DEFAULT_OUT = Path(r"D:\tmp\policy_industry_return_validation_20260824_r01\formal_return_validation.json")
DATA_START = pd.Timestamp("2023-04-04")
FOLD_DEFS = (
    {
        "id": "fold_1",
        "is_start": pd.Timestamp("2023-04-04"),
        "is_end": pd.Timestamp("2024-06-30"),
        "oos_start": pd.Timestamp("2024-07-01"),
    },
    {
        "id": "fold_2",
        "is_start": pd.Timestamp("2023-04-04"),
        "is_end": pd.Timestamp("2025-06-30"),
        "oos_start": pd.Timestamp("2025-07-01"),
    },
)
FACTOR_NAMES = (
    "rev_amt",
    "rev60",
    "net_signal",
    "bull_ratio_llm",
    "f1_nweight",
    "f7_comborev",
    "rev60_llm_bull",
    "rev60_llm_net",
    "mom_20",
)
FOCUS_FACTORS = (
    "rev_amt",
    "net_signal",
    "bull_ratio_llm",
    "f1_nweight",
    "f7_comborev",
    "rev60_llm_bull",
    "rev60_llm_net",
)
GRID_K = (3, 5, 7, 10)
GRID_FREQ = ("2W", "M")
FEE_TIERS = {
    "zero": {"2W": 0.0, "M": 0.0},
    "discount": {"2W": 0.0030, "M": 0.0020},
    "base": {"2W": 0.0065, "M": 0.0040},
    "stress": {"2W": 0.0100, "M": 0.0060},
}
AGRI_CODES = ("881101", "881102", "881103")


def turnover_between(previous: set[str], current: set[str]) -> float:
    """One-way turnover for equal-weight portfolios of the same target set."""
    if not current:
        return 0.0
    if not previous:
        return 1.0
    return float(1.0 - len(previous & current) / len(current))


def cluster_positions(positions: Iterable[int], min_gap: int) -> list[int]:
    """Keep the first event in each non-overlapping trading-day cluster."""
    result: list[int] = []
    for position in sorted(set(int(x) for x in positions)):
        if not result or position - result[-1] >= min_gap:
            result.append(position)
    return result


def _metric(series: pd.Series) -> dict[str, float]:
    series = series.dropna().astype(float)
    if series.empty:
        return {}
    nav = (1.0 + series).cumprod()
    drawdown = nav / nav.cummax() - 1.0
    cumulative = float(nav.iloc[-1] - 1.0)
    years = max(len(series) / 252.0, 1.0 / 252.0)
    annualized = float((1.0 + cumulative) ** (1.0 / years) - 1.0)
    volatility = float(series.std(ddof=1) * math.sqrt(252.0)) if len(series) > 1 else 0.0
    return {
        "cum": round(cumulative, 6),
        "ann": round(annualized, 6),
        "vol": round(volatility, 6),
        "sharpe": round(annualized / volatility, 6) if volatility > 0 else 0.0,
        "max_dd": round(float(drawdown.min()), 6),
    }


def compute_stats(portfolio: pd.Series, benchmark: pd.Series) -> dict[str, Any] | None:
    """Return comparable return/risk statistics with negative drawdown."""
    frame = pd.concat(
        [portfolio.rename("port"), benchmark.rename("bench")], axis=1
    ).dropna()
    if frame.empty:
        return None
    port = _metric(frame["port"])
    bench = _metric(frame["bench"])
    diff = frame["port"] - frame["bench"]
    benchmark_days = int(benchmark.dropna().shape[0])
    return {
        "n_days": int(len(frame)),
        "active_pct": round(len(frame) / benchmark_days, 6) if benchmark_days else 0.0,
        "port": port,
        "bench": bench,
        "excess_cum": round(port["cum"] - bench["cum"], 6),
        "excess_ann": round(port["ann"] - bench["ann"], 6),
        "win_rate": round(float((diff > 0).mean()), 6),
    }


def _distribution(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"n": 0}
    s = pd.Series(values, dtype=float)
    return {
        "n": int(len(s)),
        "mean": round(float(s.mean()), 6),
        "median": round(float(s.median()), 6),
        "p25": round(float(s.quantile(0.25)), 6),
        "p75": round(float(s.quantile(0.75)), 6),
        "positive_pct": round(float((s > 0).mean()), 6),
    }


def _period_distribution(
    portfolio: pd.Series,
    benchmark: pd.Series,
    history: list[dict[str, Any]],
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> dict[str, Any]:
    effective = [
        pd.Timestamp(item["effective"])
        for item in history
        if start <= pd.Timestamp(item["effective"]) <= end
    ]
    if not effective:
        return {"portfolio": {"n": 0}, "benchmark": {"n": 0}, "excess": {"n": 0}}
    portfolio_values: list[float] = []
    benchmark_values: list[float] = []
    excess_values: list[float] = []
    for i, begin in enumerate(effective):
        finish = effective[i + 1] - pd.Timedelta(days=1) if i + 1 < len(effective) else end
        p = portfolio.loc[begin:finish].dropna()
        b = benchmark.loc[begin:finish].dropna()
        if p.empty or b.empty:
            continue
        p_ret = float((1.0 + p).prod() - 1.0)
        b_ret = float((1.0 + b).prod() - 1.0)
        portfolio_values.append(p_ret)
        benchmark_values.append(b_ret)
        excess_values.append(p_ret - b_ret)
    return {
        "portfolio": _distribution(portfolio_values),
        "benchmark": _distribution(benchmark_values),
        "excess": _distribution(excess_values),
    }


def rotation_index(
    factor: pd.DataFrame,
    returns: pd.DataFrame,
    k: int,
    freq: str,
    min_valid: int = 8,
) -> tuple[pd.Series, list[dict[str, Any]]]:
    """Select top-k industries at r and start P&L at r+2 (one-day fill buffer)."""
    dates = factor.index.intersection(returns.index).sort_values()
    factor = factor.loc[dates]
    returns = returns.loc[dates]
    rebalance = rebalance_dates(dates, freq)
    index_of = {date: i for i, date in enumerate(dates)}
    effective_from: dict[pd.Timestamp, pd.Timestamp] = {}
    for signal in rebalance:
        i = index_of[signal]
        if i + 2 < len(dates):
            effective_from[dates[i + 2]] = signal

    portfolio = pd.Series(np.nan, index=dates, dtype=float)
    history: list[dict[str, Any]] = []
    selected: list[str] = []
    for day in dates:
        if day in effective_from:
            signal = effective_from[day]
            row = factor.loc[signal].dropna()
            row = row[row.index.isin(returns.columns)]
            if len(row) >= min_valid:
                selected = list(row.nlargest(k).index)
                history.append(
                    {
                        "signal": signal.strftime("%Y-%m-%d"),
                        "effective": day.strftime("%Y-%m-%d"),
                        "selected": selected,
                        "n_valid": int(len(row)),
                    }
                )
            else:
                selected = []
        if selected:
            values = returns.loc[day, selected].dropna()
            if not values.empty:
                portfolio.loc[day] = float(values.mean())
    return portfolio, history


def apply_fee(
    portfolio: pd.Series,
    history: list[dict[str, Any]],
    fee_rate: float,
) -> tuple[pd.Series, float]:
    """Deduct turnover * fee on each effective date and return mean turnover."""
    result = portfolio.copy()
    previous: set[str] = set()
    turnover_values: list[float] = []
    for item in history:
        current = set(item["selected"])
        turnover = turnover_between(previous, current)
        turnover_values.append(turnover)
        day = pd.Timestamp(item["effective"])
        if day in result.index and pd.notna(result.loc[day]):
            result.loc[day] = float(result.loc[day]) - turnover * fee_rate
        previous = current
    mean_turnover = float(np.mean(turnover_values)) if turnover_values else 0.0
    return result, mean_turnover


def build_panels(prices: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Build only as-of-safe industry panels used in the research grid."""
    market = market_factors(prices)
    llm = llm_factors_wide(fill_zero=False)
    llm_zero = llm_factors_wide(fill_zero=True)
    for frame in [*market.values(), *llm.values(), *llm_zero.values()]:
        frame.index = pd.to_datetime(frame.index)
    panels: dict[str, pd.DataFrame] = dict(market)
    panels.update(llm)
    panels.update({f"{name}_z": frame for name, frame in llm_zero.items()})
    panels["rev60"] = -market["mom_60"]
    panels["rev_amt"] = -market["amount_ratio_5"]
    panels["f1_nweight"] = llm["bull_ratio_llm"] * np.log1p(llm["n_llm"].fillna(0))
    panels["f7_comborev"] = rank_combo_roll(panels, ["rev60", "bull_ratio_llm"])
    panels["rev60_llm_bull"] = rank_combo(panels, ["rev60", "bull_count_z"])
    panels["rev60_llm_net"] = rank_combo(panels, ["rev60", "net_signal_z"])
    return {name: frame.sort_index() for name, frame in panels.items() if name in FACTOR_NAMES}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def source_group(name: str, paths: Iterable[Path]) -> dict[str, Any]:
    files = sorted(path for path in paths if path.is_file())
    digest = hashlib.sha256()
    for path in files:
        digest.update(str(path.relative_to(ROOT)).replace("\\", "/").encode())
        digest.update(_sha256(path).encode())
    return {
        "name": name,
        "n_files": len(files),
        "first": str(files[0].relative_to(ROOT)) if files else None,
        "last": str(files[-1].relative_to(ROOT)) if files else None,
        "sha256": digest.hexdigest(),
    }


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _event_stats(
    prices: pd.DataFrame,
    events: list[tuple[pd.Timestamp, int]],
    min_gap: int,
) -> dict[str, Any]:
    positions = cluster_positions([position for _, position in events], min_gap)
    by_position = {position: date for date, position in events}
    selected_dates = [by_position[position] for position in positions]
    agriculture = [code for code in AGRI_CODES if code in prices.columns]
    if not agriculture:
        return {"all_events": {}, "clustered_events": {}}
    output: dict[str, Any] = {}
    for label, selected in (("all_events", sorted(set(position for _, position in events))),
                            ("clustered_events", positions)):
        by_horizon: dict[str, Any] = {}
        for horizon in (1, 5, 10, 20):
            agriculture_values: list[float] = []
            benchmark_values: list[float] = []
            for position in selected:
                if position + horizon >= len(prices.index):
                    continue
                start = prices.iloc[position]
                finish = prices.iloc[position + horizon]
                agriculture_values.append(
                    float((finish[agriculture] / start[agriculture] - 1.0).dropna().mean())
                )
                benchmark_values.append(
                    float((finish / start - 1.0).dropna().mean())
                )
            excess = [a - b for a, b in zip(agriculture_values, benchmark_values)]
            by_horizon[str(horizon)] = {
                "agriculture": _distribution(agriculture_values),
                "benchmark": _distribution(benchmark_values),
                "excess": _distribution(excess),
            }
        output[label] = by_horizon
    return {
        "n_unique_trade_dates": len(set(position for _, position in events)),
        "n_clustered_trade_dates": len(positions),
        "clustered_dates": [date.strftime("%Y-%m-%d") for date in selected_dates],
        **output,
    }


def policy_audit(prices: pd.DataFrame) -> dict[str, Any]:
    """Audit official candidates and produce a clearly-labelled count proxy."""
    probe_dir = ROOT / "data" / "raw" / "policy" / "official" / "research_probe"
    v7_path = probe_dir / "official_policy_gpt56_luna.v7.jsonl"
    norm_path = probe_dir / "official_policy_gpt56_luna.v7.target_normalization.v2.jsonl"
    candidate_path = ROOT / "data" / "raw" / "policy" / "official" / "official_policy_candidates.v1.jsonl"
    v7 = _jsonl(v7_path)
    claims = [claim for row in v7 for claim in (row.get("claims") or []) if isinstance(claim, dict)]
    normalized = _jsonl(norm_path)
    scores = [float(c["strength_score"]) for c in claims if isinstance(c.get("strength_score"), (int, float))]
    candidate_rows = _jsonl(candidate_path)
    moa_rows = [row for row in candidate_rows if row.get("issuer") == "农业农村部"]
    price_index = pd.DatetimeIndex(prices.index)
    event_dates = sorted(
        {
            pd.Timestamp(row["published_at"]).normalize()
            for row in moa_rows
            if row.get("published_at")
        }
    )
    events: list[tuple[pd.Timestamp, int]] = []
    for event_date in event_dates:
        position = int(price_index.searchsorted(event_date, side="left"))
        if position < len(price_index):
            events.append((event_date, position))

    legacy_paths = sorted((ROOT / "data" / "factor" / "daily").glob("*.json"))
    legacy_rows: list[dict[str, Any]] = []
    legacy_parse_failures: list[str] = []
    for path in legacy_paths:
        if path.name == "dynamic_pool.json":
            continue
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            legacy_parse_failures.append(str(path.relative_to(ROOT)))
            continue
        if isinstance(row, dict):
            legacy_rows.append(row)
    legacy_real_items = [
        item
        for row in legacy_rows
        for item in row.get("items", [])
        if item.get("classification") in ("confirmed_real", "likely_real")
    ]
    legacy_sources: dict[str, int] = {}
    for item in legacy_real_items:
        source = str(item.get("source") or "")
        legacy_sources[source] = legacy_sources.get(source, 0) + 1
    legacy_dates = sorted(pd.Timestamp(row.get("date")) for row in legacy_rows if row.get("date"))
    policy = {
        "official_candidate_proxy": {
            "source": str(candidate_path.relative_to(ROOT)),
            "n_all_candidates": len(candidate_rows),
            "n_moa_candidates": len(moa_rows),
            "date_start": event_dates[0].strftime("%Y-%m-%d") if event_dates else None,
            "date_end": event_dates[-1].strftime("%Y-%m-%d") if event_dates else None,
            "event_alignment": "publication date mapped to next available industry-index date",
            "event_study": _event_stats(prices, events, min_gap=20),
            "status": "exploratory_proxy_only",
        },
        "official_v7_eligibility": {
            "source": str(v7_path.relative_to(ROOT)),
            "docs": len(v7),
            "claims": len(claims),
            "observed_claims": sum(c.get("status") == "observed" for c in claims),
            "date_start": min((row.get("published_at") for row in v7 if row.get("published_at")), default=None),
            "date_end": max((row.get("published_at") for row in v7 if row.get("published_at")), default=None),
            "issuers": sorted({(row.get("document_extraction") or {}).get("issuer") for row in v7}),
            "strength_score": {
                "n": len(scores),
                "mean": round(float(np.mean(scores)), 6) if scores else None,
                "min": min(scores) if scores else None,
                "max": max(scores) if scores else None,
                "human_reviewed": False,
            },
            "target_id_nonnull": sum(c.get("target_id") is not None for c in claims),
            "normalization_records": len(normalized),
            "normalization_matched_subsets": sum(bool(row.get("matched_subsets")) for row in normalized),
            "normalization_target_status": sorted({row.get("target_status") for row in normalized}),
            "status": "not_eligible_for_formal_return_validation",
        },
        "legacy_daily_factor_audit": {
            "n_files": len(legacy_rows),
            "date_start": legacy_dates[0].strftime("%Y-%m-%d") if legacy_dates else None,
            "date_end": legacy_dates[-1].strftime("%Y-%m-%d") if legacy_dates else None,
            "item_count_nonzero_days": sum(int(row.get("item_count", 0) or 0) > 0 for row in legacy_rows),
            "real_signal_days": sum(int(row.get("policy_real_count", 0) or 0) > 0 for row in legacy_rows),
            "active_sector_days": sum(bool(row.get("active_sectors")) for row in legacy_rows),
            "real_item_sources": dict(sorted(legacy_sources.items())),
            "parse_failures": legacy_parse_failures,
            "status": "legacy_exploratory_only_source_and_mapping_not_frozen",
        },
        "conclusion": (
            "official v7 policy cards do not yet have stable target IDs, reviewed strength scores, "
            "or a long cross-sectional target history; the candidate-count event study is a proxy "
            "and must not be promoted to a policy factor result."
        ),
    }
    return policy


def _evaluate(
    entry: dict[str, Any],
    benchmark: pd.Series,
    start: pd.Timestamp,
    end: pd.Timestamp,
    fee_tier: str,
) -> dict[str, Any]:
    portfolio, turnover = apply_fee(
        entry["portfolio"], entry["history"], FEE_TIERS[fee_tier][entry["freq"]]
    )
    stats = compute_stats(portfolio.loc[start:end], benchmark.loc[start:end])
    if stats is None:
        return {"stats": None, "turnover_per_rebalance": round(turnover, 6), "n_rebalance": 0}
    stats["period_distribution"] = _period_distribution(
        portfolio, benchmark, entry["history"], start, end
    )
    stats["turnover_per_rebalance"] = round(turnover, 6)
    stats["n_rebalance"] = sum(
        start <= pd.Timestamp(item["effective"]) <= end for item in entry["history"]
    )
    return {"stats": stats}


def _select(
    entries: dict[tuple[str, int, str], dict[str, Any]],
    benchmark: pd.Series,
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> list[dict[str, Any]]:
    ranked: list[dict[str, Any]] = []
    for key, entry in entries.items():
        evaluated = _evaluate(entry, benchmark, start, end, "base")
        stats = evaluated["stats"]
        if not stats or stats["n_days"] < 100 or stats["active_pct"] < 0.8:
            continue
        ranked.append(
            {
                "factor": key[0],
                "k": key[1],
                "freq": key[2],
                "is_base": evaluated,
                "sort_sharpe": stats["port"]["sharpe"],
                "sort_excess_ann": stats["excess_ann"],
            }
        )
    return sorted(ranked, key=lambda row: (row["sort_sharpe"], row["sort_excess_ann"]), reverse=True)


def _clean_selection(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "factor": row["factor"],
        "k": row["k"],
        "freq": row["freq"],
        "sort_sharpe": row["sort_sharpe"],
        "sort_excess_ann": row["sort_excess_ann"],
        "is_base": row["is_base"],
    }


def industry_validation(prices: pd.DataFrame) -> dict[str, Any]:
    returns = prices.pct_change(fill_method=None)
    panels = build_panels(prices)
    benchmark = returns.mean(axis=1, skipna=True).rename("equal_weight_all_industries")
    entries: dict[tuple[str, int, str], dict[str, Any]] = {}
    for factor in FACTOR_NAMES:
        for k in GRID_K:
            for freq in GRID_FREQ:
                portfolio, history = rotation_index(panels[factor], returns, k, freq)
                entries[(factor, k, freq)] = {
                    "factor": factor,
                    "k": k,
                    "freq": freq,
                    "portfolio": portfolio,
                    "history": history,
                }

    end = prices.index.max()
    folds: list[dict[str, Any]] = []
    for definition in FOLD_DEFS:
        oos_end = min(end, pd.Timestamp("2025-06-30") if definition["id"] == "fold_1" else end)
        ranked = _select(entries, benchmark, definition["is_start"], definition["is_end"])
        if not ranked:
            folds.append({"id": definition["id"], "status": "no_eligible_selection"})
            continue
        selected = ranked[0]
        key = (selected["factor"], selected["k"], selected["freq"])
        result: dict[str, Any] = {
            "id": definition["id"],
            "is": {
                "start": definition["is_start"].strftime("%Y-%m-%d"),
                "end": definition["is_end"].strftime("%Y-%m-%d"),
            },
            "oos": {
                "start": definition["oos_start"].strftime("%Y-%m-%d"),
                "end": oos_end.strftime("%Y-%m-%d"),
            },
            "selected": _clean_selection(selected),
            "is_top5": [_clean_selection(row) for row in ranked[:5]],
            "oos": {},
        }
        for tier in FEE_TIERS:
            result["oos"][f"selected_{tier}"] = _evaluate(
                entries[key], benchmark, definition["oos_start"], oos_end, tier
            )
        controls: dict[str, Any] = {
            "equal_weight_all_industries": {
                "stats": compute_stats(
                    benchmark.loc[definition["oos_start"] : oos_end],
                    benchmark.loc[definition["oos_start"] : oos_end],
                )
            }
        }
        for factor in ("rev60", "rev_amt"):
            control_entry = entries[(factor, selected["k"], selected["freq"])]
            controls[f"{factor}_same_k_freq"] = {
                "config": {"factor": factor, "k": selected["k"], "freq": selected["freq"]},
                "base": _evaluate(
                    control_entry, benchmark, definition["oos_start"], oos_end, "base"
                ),
                "stress": _evaluate(
                    control_entry, benchmark, definition["oos_start"], oos_end, "stress"
                ),
            }
        result["oos_controls"] = controls
        fixed: dict[str, Any] = {}
        for factor in FOCUS_FACTORS:
            fixed_entry = entries[(factor, 5, "M")]
            fixed[factor] = {
                "base": _evaluate(
                    fixed_entry, benchmark, definition["oos_start"], oos_end, "base"
                ),
                "stress": _evaluate(
                    fixed_entry, benchmark, definition["oos_start"], oos_end, "stress"
                ),
            }
        result["fixed_k5_M"] = fixed
        folds.append(result)

    coverage = {}
    for factor in FACTOR_NAMES:
        frame = panels[factor].reindex(prices.index)
        valid = frame.notna().sum(axis=1)
        coverage[factor] = {
            "n_signal_days": int((valid > 0).sum()),
            "median_valid_industries": int(valid[valid > 0].median()) if (valid > 0).any() else 0,
            "pct_days_at_least_8": round(float((valid >= 8).mean()), 6),
            "pct_days_at_least_10": round(float((valid >= 10).mean()), 6),
        }
    return {
        "data": {
            "start": prices.index.min().strftime("%Y-%m-%d"),
            "end": prices.index.max().strftime("%Y-%m-%d"),
            "n_days": int(len(prices)),
            "n_industries": int(prices.shape[1]),
            "benchmark": "daily equal-weight of all available industry-index returns",
            "execution": "signal at r close, fill at r+1, first P&L return r+2",
            "min_valid_industries": 8,
            "fee_tiers": FEE_TIERS,
        },
        "factor_coverage": coverage,
        "folds": folds,
        "conclusion_boundary": (
            "The selected OOS portfolio is a return validation of a research signal, not a clean "
            "factor Alpha claim: the same data still contains static universe/survivorship and "
            "industry-index construction risks, and the rev60 control is a major component of "
            "the combined factors."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    prices = load_returns()
    prices.index = pd.to_datetime(prices.index)
    prices = prices.sort_index()
    industry = industry_validation(prices)
    policy = policy_audit(prices)
    input_groups = [
        source_group("industry_index", (ROOT / "data" / "raw" / "market" / "industry_ths").glob("*.csv")),
        source_group("industry_llm", (ROOT / "data" / "factor" / "daily" / "industry_llm").glob("*.json")),
        source_group("industry_mapping", [ROOT / "data" / "reports" / "industry_ths_map.json"]),
        source_group("registered_catalog", [ROOT / "data" / "factor" / "registered_industry_factors.json"]),
        source_group(
            "policy_candidates",
            [
                ROOT / "data" / "raw" / "policy" / "official" / "official_policy_candidates.v1.jsonl",
                ROOT / "data" / "raw" / "policy" / "official" / "research_probe" / "official_policy_gpt56_luna.v7.jsonl",
                ROOT / "data" / "raw" / "policy" / "official" / "research_probe" / "official_policy_gpt56_luna.v7.target_normalization.v2.jsonl",
            ],
        ),
    ]
    payload = {
        "schema": "research-policy-industry-return-validation-v1",
        "generated": "2026-08-24",
        "research_only": True,
        "no_network": True,
        "script_sha256": _sha256(Path(__file__)),
        "input_groups": input_groups,
        "industry": industry,
        "policy": policy,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {args.out}")
    for fold in industry["folds"]:
        selected = fold.get("selected", {})
        base = fold.get("oos", {}).get("selected_base", {}).get("stats") or {}
        print(
            f"{fold['id']}: {selected.get('factor')} k{selected.get('k')} {selected.get('freq')} "
            f"OOS base ann={base.get('port', {}).get('ann')} "
            f"excess={base.get('excess_ann')} max_dd={base.get('port', {}).get('max_dd')}"
        )
    print("policy_status=", policy["official_v7_eligibility"]["status"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
