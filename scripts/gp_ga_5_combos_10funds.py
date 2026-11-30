"""Research-only GP后因子筛选、GA组合和十只基金观察实验。

筛选只使用前 12 个 as-of 月份的逐月 IC；最后 5 个月只用于观察。
结果不注册因子、不解锁 Gate，也不代表生产或投资建议。
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import rankdata, spearmanr

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.config import DATA_DIR
from core.factor_utils import load_source_identified_nav_data
from scripts.ga_factor_combine import run_ga


ASOF_DIR = DATA_DIR / "factor" / "tsfresh" / "asof"
REGISTRY_PATH = DATA_DIR / "factor" / "registered_factors.json"
GP_PATH = DATA_DIR / "factor" / "ic" / "gp_evolve_2026-08-19_multiseed.json"
OUT_DIR = ROOT / "results" / "research"


def _direction(value: object) -> int:
    return 1 if str(value) in {"1", "+"} else -1


def _asof_frames(
    files: list[Path],
    candidate_names: set[str],
) -> tuple[list[pd.Timestamp], dict[pd.Timestamp, pd.DataFrame]]:
    dates: list[pd.Timestamp] = []
    frames: dict[pd.Timestamp, pd.DataFrame] = {}
    for path in files:
        dt = pd.Timestamp(path.stem.rsplit("_", 1)[1])
        header = pd.read_csv(path, nrows=0).columns
        columns = [name for name in candidate_names if name in header]
        frame = pd.read_csv(path, usecols=["fund_code", *columns])
        frame["fund_code"] = frame["fund_code"].astype(str).str.zfill(6)
        frame = frame.drop_duplicates("fund_code").set_index("fund_code")
        dates.append(dt)
        frames[dt] = frame
    return dates, frames


def _forward_returns(
    nav_data: dict[str, pd.DataFrame],
    dates: list[pd.Timestamp],
    forward_days: int,
) -> dict[pd.Timestamp, pd.Series]:
    wide = pd.DataFrame(
        {code: frame.set_index("date")["nav"] for code, frame in nav_data.items()}
    ).sort_index().ffill()
    returns: dict[pd.Timestamp, pd.Series] = {}
    for dt in dates:
        current = wide.index.searchsorted(dt, side="right") - 1
        future = current + forward_days
        if current < 0 or future >= len(wide):
            continue
        now = wide.iloc[current]
        then = wide.iloc[future]
        returns[dt] = (then / now - 1).where((now > 0) & (then > 0)).dropna()
    return returns


def _spearman_columns(frame: pd.DataFrame, target: pd.Series) -> pd.Series:
    common = target.index.intersection(frame.index)
    if len(common) < 30:
        return pd.Series(0.0, index=frame.columns)
    values = frame.reindex(common).to_numpy(dtype=float)
    y = target.reindex(common).to_numpy(dtype=float)
    valid_y = np.isfinite(y)
    values = values[valid_y]
    y = y[valid_y]
    if len(y) < 30:
        return pd.Series(0.0, index=frame.columns)

    # All current as-of panels are dense; retain a per-column fallback for
    # future snapshots that introduce missing values.
    if np.isfinite(values).all():
        x_rank = np.apply_along_axis(rankdata, 0, values)
        y_rank = rankdata(y)
        x_centered = x_rank - x_rank.mean(axis=0)
        y_centered = y_rank - y_rank.mean()
        denominator = np.sqrt(
            (x_centered * x_centered).sum(axis=0) * (y_centered * y_centered).sum()
        )
        corr = np.divide(
            (x_centered * y_centered[:, None]).sum(axis=0),
            denominator,
            out=np.zeros(values.shape[1], dtype=float),
            where=denominator > 1e-12,
        )
        return pd.Series(corr, index=frame.columns)

    output: dict[str, float] = {}
    for index, name in enumerate(frame.columns):
        x = values[:, index]
        mask = np.isfinite(x)
        output[name] = float(spearmanr(x[mask], y[mask]).statistic) if mask.sum() >= 30 else 0.0
    return pd.Series(output)


def _build_ic_vectors(
    dates: list[pd.Timestamp],
    frames: dict[pd.Timestamp, pd.DataFrame],
    returns: dict[pd.Timestamp, pd.Series],
    directions: dict[str, int],
) -> dict[str, list[float]]:
    names = sorted(directions)
    vectors = {name: [] for name in names}
    for dt in dates:
        ics = _spearman_columns(frames[dt], returns[dt])
        for name in names:
            vectors[name].append(float(ics.get(name, 0.0)) * directions[name])
    return vectors


def _normalise_weights(weights: np.ndarray) -> np.ndarray:
    weights = np.abs(np.asarray(weights, dtype=float))
    total = weights.sum()
    return weights / total if total > 1e-12 else np.zeros_like(weights)


def _score_frame(frame: pd.DataFrame, names: list[str], directions: dict[str, int]) -> pd.DataFrame:
    directed = frame[names].mul(pd.Series({name: directions[name] for name in names}), axis="columns")
    return directed.rank(pct=True, method="average")


def _safe_spearman(left: pd.Series, right: pd.Series) -> float:
    valid = left.notna() & right.notna()
    if valid.sum() < 30:
        return 0.0
    value = spearmanr(left[valid], right[valid]).statistic
    return float(value) if np.isfinite(value) else 0.0


def _evaluate_combo(
    seed: int,
    weights: np.ndarray,
    names: list[str],
    dates: list[pd.Timestamp],
    frames: dict[pd.Timestamp, pd.DataFrame],
    returns: dict[pd.Timestamp, pd.Series],
    sample_codes: list[str],
    test_start: int,
    directions: dict[str, int],
) -> tuple[dict, list[dict]]:
    test_dates = dates[test_start:]
    all_scores: list[float] = []
    all_returns: list[float] = []
    sample_scores: dict[str, list[float]] = {code: [] for code in sample_codes}
    sample_returns: dict[str, list[float]] = {code: [] for code in sample_codes}
    sample_equal_returns: list[float] = []
    top_returns: list[float] = []
    bottom_returns: list[float] = []

    for dt in test_dates:
        ranks = _score_frame(frames[dt], names, directions)
        scores = ranks.to_numpy(dtype=float) @ weights
        score_series = pd.Series(scores, index=ranks.index).dropna()
        ret = returns[dt]
        common = score_series.index.intersection(ret.index)
        all_scores.extend(score_series.reindex(common).tolist())
        all_returns.extend(ret.reindex(common).tolist())

        sample = score_series.reindex(sample_codes).dropna()
        sample_ret = ret.reindex(sample.index).dropna()
        common_sample = sample.index.intersection(sample_ret.index)
        sample = sample.reindex(common_sample)
        sample_ret = sample_ret.reindex(common_sample)
        if len(common_sample) >= 1:
            sample_equal_returns.append(float(sample_ret.mean()))
        for code in common_sample:
            sample_scores[code].append(float(sample[code]))
            sample_returns[code].append(float(sample_ret[code]))
        if len(common_sample) >= 2:
            ordered = sample.sort_values(ascending=False).index
            k = max(1, len(ordered) // 2)
            top_returns.append(float(sample_ret.reindex(ordered[:k]).mean()))
            bottom_returns.append(float(sample_ret.reindex(ordered[-k:]).mean()))

    fund_rows: list[dict] = []
    fund_mean_scores = {
        code: float(np.mean(values)) if values else 0.0
        for code, values in sample_scores.items()
    }
    score_order = sorted(sample_codes, key=lambda code: (-fund_mean_scores[code], code))
    score_rank = {code: index + 1 for index, code in enumerate(score_order)}
    for code in sample_codes:
        values = sample_returns[code]
        fund_rows.append({
            "combo_seed": seed,
            "fund_code": code,
            "mean_score": round(fund_mean_scores[code], 8),
            "score_rank_within_sample": score_rank[code],
            "mean_forward_return": round(float(np.mean(values)), 8) if values else None,
            "positive_forward_return_pct": round(float(np.mean(np.asarray(values) > 0) * 100), 4) if values else None,
            "n_test_observations": len(values),
        })

    score_series = pd.Series(all_scores)
    return_series = pd.Series(all_returns)
    summary = {
        "seed": seed,
        "train_fitness": None,
        "test_score_ic_all_funds": round(_safe_spearman(score_series, return_series), 8),
        "test_mean_forward_return_all_funds": round(float(return_series.mean()), 8) if len(return_series) else None,
        "test_positive_forward_return_pct_all_funds": round(float((return_series > 0).mean() * 100), 4) if len(return_series) else None,
        "sample_equal_weight_mean_forward_return": round(float(np.mean(sample_equal_returns)), 8) if sample_equal_returns else None,
        "sample_equal_weight_positive_period_pct": round(float(np.mean(np.asarray(sample_equal_returns) > 0) * 100), 4) if sample_equal_returns else None,
        "sample_top_half_mean_forward_return": round(float(np.mean(top_returns)), 8) if top_returns else None,
        "sample_bottom_half_mean_forward_return": round(float(np.mean(bottom_returns)), 8) if bottom_returns else None,
        "sample_top_minus_bottom": round(float(np.mean(top_returns) - np.mean(bottom_returns)), 8) if top_returns and bottom_returns else None,
        "weights": {name: round(float(weight), 8) for name, weight in zip(names, weights)},
    }
    return summary, fund_rows


def run_experiment(
    *,
    target_ic: float = 0.2,
    n_factors: int = 20,
    train_months: int = 12,
    forward_days: int = 20,
    sample_seed: int = 20260819,
    ga_seeds: tuple[int, ...] = (11, 22, 33, 44, 55),
    pop_size: int = 80,
    generations: int = 40,
) -> tuple[dict, list[dict]]:
    registry = json.loads(REGISTRY_PATH.read_text(encoding="utf-8")).get("factors", {})
    gp_payload = json.loads(GP_PATH.read_text(encoding="utf-8"))
    gp_inputs = set(gp_payload.get("result", {}).get("factor_names", []))
    files = sorted(ASOF_DIR.glob("tsfresh_features_*.csv"))
    if len(files) <= train_months:
        raise ValueError(f"as-of snapshots不足: {len(files)} <= train_months={train_months}")

    candidate_names = {
        name for name, info in registry.items()
        if info.get("source") == "tsfresh" and info.get("lifecycle") in (None, "active", "candidate")
    }
    dates, frames = _asof_frames(files, candidate_names)
    nav_data = load_source_identified_nav_data(252)
    returns = _forward_returns(nav_data, dates, forward_days)
    dates = [dt for dt in dates if dt in returns and dt in frames]
    frames = {dt: frames[dt] for dt in dates}
    available_names = set(frames[dates[0]].columns)
    directions = {
        name: _direction(registry[name].get("direction", 1))
        for name in candidate_names & available_names
    }
    vectors = _build_ic_vectors(dates, frames, returns, directions)

    train_means = {
        name: float(np.mean(values[:train_months]))
        for name, values in vectors.items()
        if len(values) == len(dates)
    }
    selected = sorted(
        train_means,
        key=lambda name: (abs(train_means[name] - target_ic), name),
    )[:n_factors]
    if len(selected) < n_factors:
        raise ValueError(f"可选因子不足: {len(selected)} < {n_factors}")

    ic_matrix = np.array([[vectors[name][i] for name in selected] for i in range(len(dates))])
    train_matrix = ic_matrix[:train_months]
    corr = np.nan_to_num(np.corrcoef(train_matrix.T), nan=0.0)
    sample_pool = sorted(set(nav_data).intersection(*[set(frames[dt].index) for dt in dates]))
    if len(sample_pool) < 10:
        raise ValueError(f"样本池不足: {len(sample_pool)} < 10")
    sample_codes = sorted(np.random.default_rng(sample_seed).choice(sample_pool, size=10, replace=False).tolist())

    combos: list[dict] = []
    fund_rows: list[dict] = []
    for seed in ga_seeds:
        raw_weights, fitness = run_ga(
            train_matrix[:train_months],
            len(selected),
            factor_names=selected,
            corr_matrix=corr,
            pop_size=pop_size,
            n_generations=generations,
            verbose=False,
            stream=False,
            seed=seed,
        )
        weights = _normalise_weights(raw_weights)
        summary, rows = _evaluate_combo(
            seed, weights, selected, dates, frames, returns,
            sample_codes, train_months, directions,
        )
        summary["train_fitness"] = round(float(fitness), 8)
        combos.append(summary)
        fund_rows.extend(rows)

    test_returns = [
        float(returns[dt].reindex(sample_codes).dropna().mean())
        for dt in dates[train_months:]
    ]
    baseline = {
        "name": "equal_weight_10_funds",
        "mean_forward_return": round(float(np.mean(test_returns)), 8),
        "positive_period_pct": round(float(np.mean(np.asarray(test_returns) > 0) * 100), 4),
        "n_periods": len(test_returns),
    }
    for code in sample_codes:
        values = [float(returns[dt].get(code)) for dt in dates[train_months:] if pd.notna(returns[dt].get(code))]
        fund_rows.append({
            "combo_seed": "equal_weight_baseline",
            "fund_code": code,
            "mean_score": None,
            "score_rank_within_sample": None,
            "mean_forward_return": round(float(np.mean(values)), 8) if values else None,
            "positive_forward_return_pct": round(float(np.mean(np.asarray(values) > 0) * 100), 4) if values else None,
            "n_test_observations": len(values),
        })

    selection_rows = []
    for rank, name in enumerate(selected, 1):
        info = registry.get(name, {})
        selection_rows.append({
            "rank": rank,
            "name": name,
            "train_ic": round(train_means[name], 8),
            "distance_to_target": round(abs(train_means[name] - target_ic), 8),
            "registered_mean_ic": info.get("mean_ic"),
            "registered_wf_oos_ic": info.get("wf_oos_ic"),
            "direction": directions[name],
            "in_gp_input": name in gp_inputs,
        })

    artifact = {
        "experiment": "gp_post_factor_selection_ga_5_combos_10_funds",
        "run_date": gp_payload.get("date", "2026-08-19"),
        "status": "research_only",
        "gate_snapshot": {
            "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
            "gate_unlock": False,
            "production_allowed": False,
        },
        "selection": {
            "target_ic": target_ic,
            "selection_metric": "asof_train_mean_direction_adjusted_spearman_ic",
            "selection_source": "data/factor/tsfresh/asof/*.csv + approved NAV",
            "train_months": train_months,
            "requested_factors": n_factors,
            "selected_factors": selection_rows,
            "selected_train_ic_min": round(min(train_means[name] for name in selected), 8),
            "selected_train_ic_max": round(max(train_means[name] for name in selected), 8),
            "selected_train_ic_mean": round(float(np.mean([train_means[name] for name in selected])), 8),
            "gp_input_factor_count": sum(name in gp_inputs for name in selected),
        },
        "data": {
            "approved_nav_funds": len(nav_data),
            "asof_months": len(dates),
            "train_dates": [str(dt.date()) for dt in dates[:train_months]],
            "test_dates": [str(dt.date()) for dt in dates[train_months:]],
            "forward_days": forward_days,
            "test_note": "test months are not used for factor selection or GA fitness",
        },
        "sample": {
            "seed": sample_seed,
            "n_funds": len(sample_codes),
            "fund_codes": sample_codes,
        },
        "ga": {
            "seeds": list(ga_seeds),
            "pop_size": pop_size,
            "generations": generations,
            "corr_penalty": 0.3,
            "combos": combos,
        },
        "baseline": baseline,
        "limitations": [
            "IC≈0.2 的严格目标在当前训练数据中不可满足；结果使用距离目标最近的20个因子。",
            "五套组合共享同一训练矩阵，差异来自固定GA随机种子，不是五个独立时间样本。",
            "十只基金是固定随机观察样本，不构成全市场显著性结论。",
        ],
    }
    return artifact, fund_rows


def main() -> None:
    parser = argparse.ArgumentParser(description="GP后20因子、5套GA组合、10只基金研究实验")
    parser.add_argument("--output-json", default=str(OUT_DIR / "gp_ga_5_combos_10funds_2026-08-19.json"))
    parser.add_argument("--output-csv", default=str(OUT_DIR / "gp_ga_5_combos_10funds_2026-08-19.csv"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    artifact, rows = run_experiment()
    json_path = Path(args.output_json)
    csv_path = Path(args.output_csv)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(artifact, ensure_ascii=False, indent=2), encoding="utf-8")
    pd.DataFrame(rows).to_csv(csv_path, index=False, encoding="utf-8-sig")
    print(json.dumps({
        "json": str(json_path),
        "csv": str(csv_path),
        "fund_codes": artifact["sample"]["fund_codes"],
        "selected_train_ic": [
            artifact["selection"]["selected_train_ic_min"],
            artifact["selection"]["selected_train_ic_max"],
        ],
        "combos": len(artifact["ga"]["combos"]),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
