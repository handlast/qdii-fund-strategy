"""自定义因子挖掘：从NAV数据中构建高IC非线性信号。

测试因子（nav_前缀标识NAV来源）：
1. nav_dd_recovery — 回撤恢复质量（深度回撤快速恢复能力）
2. nav_tail_adj_return — 尾部风险调整收益（5%分位数风险）
3. nav_updown_capture — 上下行捕获比（涨多跌少能力）
4. nav_dd_pattern — 回撤模式评分（浅回撤+快恢复=高分）
5. nav_consistency — 滚动收益一致性（正收益占比+稳定性）
6. nav_calmar_2y — 近2年Calmar比率（比全量Calmar更有时效性）
7. nav_recovery_days — 最大回撤恢复天数（越少越好）
8. nav_skewness — 收益偏度（正偏度=大涨小跌）

用法：
    python scripts/custom_factors.py
    python scripts/custom_factors.py --min-nav 120  # 最少NAV天数
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.ic_engine import compute_ic
from scripts._backtest_common import (
    DEFAULT_RETURN_BASIS,
    get_period_return,
    load_nav_frames_strict,
    select_return_nav_frame,
)

DATA_DIR = _ROOT / "data" / "historical"
NAV_DIR = DATA_DIR / "nav"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)


def load_nav_data(
    min_len: int = 252,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> dict[str, pd.DataFrame]:
    data, rejected = load_nav_frames_strict(
        nav_dir=NAV_DIR,
        min_days=min_len,
        return_basis=return_basis,
    )
    if rejected:
        log.warning("nav_contract_rejected: %d NAV files excluded", len(rejected))
    return data


def build_segments() -> list[dict]:
    regimes = pd.read_csv(DATA_DIR / "regimes.csv", parse_dates=["date"])
    regimes["prev"] = regimes["regime"].shift(1)
    regimes["new_seg"] = regimes["regime"] != regimes["prev"]
    seg_ids = regimes["new_seg"].cumsum()
    segments = []
    for sid, grp in regimes.groupby(seg_ids):
        regime = grp["regime"].iloc[0]
        if regime == "unknown":
            continue
        start, end = grp["date"].iloc[0], grp["date"].iloc[-1]
        if max(1, (end - start).days / 30) < 2:
            continue
        segments.append({"regime": regime, "start": start, "end": end})
    return segments


# ── 因子计算 ──────────────────────────────────────────────────────────────


def compute_dd_recovery_quality(nav: np.ndarray) -> float:
    """回撤恢复质量：深度回撤的恢复速度加权均值。

    逻辑：深度回撤+快速恢复 > 浅回撤+慢恢复。
    高分 = 经理在大跌后能快速修复净值。
    """
    peak = np.maximum.accumulate(nav)
    dd = (nav - peak) / peak  # 负值

    # 找回撤段（dd < -3% 的连续区间）
    in_dd = dd < -0.03
    episodes: list[tuple[float, int]] = []  # (depth, recovery_days)

    i = 0
    while i < len(nav):
        if not in_dd[i]:
            i += 1
            continue
        # 找回撤起点（peak位置）
        trough_idx = i
        trough_val = dd[i]
        while i < len(nav) and in_dd[i]:
            if dd[i] < trough_val:
                trough_val = dd[i]
                trough_idx = i
            i += 1
        # 找恢复点（nav回到peak）
        depth = abs(trough_val)
        recovery_days = 0
        for j in range(trough_idx, len(nav)):
            if nav[j] >= peak[trough_idx]:
                recovery_days = j - trough_idx
                break
        else:
            recovery_days = len(nav) - trough_idx  # 未恢复
        if depth > 0.03 and recovery_days > 0:
            episodes.append((depth, recovery_days))

    if not episodes:
        return 0.0

    # 恢复速度 = depth / recovery_days，按depth加权
    speeds = [d / max(r, 1) for d, r in episodes]
    weights = [d for d, _ in episodes]
    total_w = sum(weights)
    if total_w < 1e-8:
        return 0.0
    return sum(s * w for s, w in zip(speeds, weights)) / total_w


def compute_tail_risk_adj_return(nav: np.ndarray) -> float:
    """尾部风险调整收益：年化收益 / |5%分位日收益|。

    逻辑：同样的收益，尾部风险越小越好。
    比Sharpe更关注极端下行。
    """
    dr = np.diff(nav) / nav[:-1]
    if len(dr) < 60:
        return 0.0
    tail = abs(np.percentile(dr, 5))
    if tail < 1e-8:
        return 0.0
    years = len(nav) / 252
    ann_ret = (nav[-1] / nav[0]) ** (1 / max(years, 0.1)) - 1
    return ann_ret / tail


def compute_up_down_capture(nav: np.ndarray) -> float:
    """上下行捕获比：上涨日均收益 / |下跌日均收益|。

    逻辑：>1 = 涨多跌少，<1 = 涨少跌多。
    直接衡量经理的择时能力。
    """
    dr = np.diff(nav) / nav[:-1]
    up = dr[dr > 0]
    down = dr[dr < 0]
    if len(up) < 10 or len(down) < 10:
        return 1.0
    return float(np.mean(up) / abs(np.mean(down)))


def compute_drawdown_pattern(nav: np.ndarray) -> float:
    """回撤模式评分：综合深度、频率、恢复速度。

    score = (1 - avg_depth) * recovery_rate * (1 / (1 + dd_count))
    高分 = 浅回撤 + 快恢复 + 少次数。
    """
    peak = np.maximum.accumulate(nav)
    dd = (nav - peak) / peak

    # 统计回撤次数（>3%）
    in_dd = dd < -0.03
    dd_count = 0
    depths: list[float] = []
    i = 0
    while i < len(nav):
        if not in_dd[i]:
            i += 1
            continue
        dd_count += 1
        min_dd = 0.0
        while i < len(nav) and in_dd[i]:
            min_dd = min(min_dd, dd[i])
            i += 1
        depths.append(abs(min_dd))

    if dd_count == 0:
        return 1.0

    avg_depth = np.mean(depths) if depths else 0.5
    years = len(nav) / 252
    dd_per_year = dd_count / max(years, 0.5)

    # 恢复率：已恢复的回撤占比
    recovered = 0
    total = 0
    i = 0
    while i < len(nav):
        if not in_dd[i]:
            i += 1
            continue
        total += 1
        trough_val = dd[i]
        trough_idx = i
        while i < len(nav) and in_dd[i]:
            if dd[i] < trough_val:
                trough_val = dd[i]
                trough_idx = i
            i += 1
        # 检查是否恢复
        for j in range(trough_idx, len(nav)):
            if nav[j] >= peak[trough_idx]:
                recovered += 1
                break

    recovery_rate = recovered / max(total, 1)
    return (1 - min(avg_depth, 1.0)) * recovery_rate / (1 + dd_per_year)


def compute_rolling_consistency(nav: np.ndarray) -> float:
    """滚动收益一致性：60日滚动收益的正收益率 × (1 - 变异系数)。

    逻辑：稳定赚钱 > 偶尔大赚偶尔大亏。
    """
    if len(nav) < 120:
        return 0.0
    window = 60
    rolling_ret = np.array([
        nav[i] / nav[i - window] - 1
        for i in range(window, len(nav))
    ])
    if len(rolling_ret) < 5:
        return 0.0
    pos_rate = float(np.mean(rolling_ret > 0))
    cv = float(np.std(rolling_ret) / abs(np.mean(rolling_ret))) if abs(np.mean(rolling_ret)) > 1e-8 else 1.0
    return pos_rate * max(0, 1 - cv)


def compute_calmar_2y(nav: np.ndarray) -> float:
    """近2年Calmar比率：比全量Calmar更有时效性。"""
    recent = nav[-504:] if len(nav) >= 504 else nav
    if len(recent) < 120:
        return 0.0
    peak = np.maximum.accumulate(recent)
    dd = (recent - peak) / peak
    max_dd = abs(float(np.min(dd)))
    if max_dd < 1e-8:
        return 0.0
    years = len(recent) / 252
    ann_ret = (recent[-1] / recent[0]) ** (1 / max(years, 0.1)) - 1
    return ann_ret / max_dd


def compute_max_recovery_days(nav: np.ndarray) -> float:
    """最大回撤恢复天数（越少越好，取负数使方向一致）。"""
    peak = np.maximum.accumulate(nav)
    dd = (nav - peak) / peak
    max_dd_idx = int(np.argmin(dd))
    # 从最大回撤点找恢复
    for i in range(max_dd_idx, len(nav)):
        if nav[i] >= peak[max_dd_idx]:
            return -(i - max_dd_idx)  # 负数：恢复越快越好
    return -(len(nav) - max_dd_idx)  # 未恢复


def compute_nav_skewness(nav: np.ndarray) -> float:
    """收益偏度：正偏度 = 大涨小跌，负偏度 = 大跌小涨。"""
    dr = np.diff(nav) / nav[:-1]
    if len(dr) < 60:
        return 0.0
    mean = np.mean(dr)
    std = np.std(dr)
    if std < 1e-8:
        return 0.0
    return float(np.mean(((dr - mean) / std) ** 3))


# ── 因子注册 ──────────────────────────────────────────────────────────────

CUSTOM_FACTORS = {
    "nav_dd_recovery": (compute_dd_recovery_quality, 1),          # 越大越好
    "nav_tail_adj_return": (compute_tail_risk_adj_return, 1),    # 越大越好
    "nav_updown_capture": (compute_up_down_capture, 1),          # 越大越好
    "nav_dd_pattern": (compute_drawdown_pattern, 1),             # 越大越好
    "nav_consistency": (compute_rolling_consistency, 1),         # 越大越好
    "nav_calmar_2y": (compute_calmar_2y, 1),                     # 越大越好
    "nav_recovery_days": (compute_max_recovery_days, 1),         # 负数，越大（越少天）越好
    "nav_skewness": (compute_nav_skewness, 1),                   # 越大越好
}


def compute_custom_factors(
    nav_df: pd.DataFrame,
    as_of: pd.Timestamp,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> dict[str, float]:
    frame = select_return_nav_frame(
        nav_df,
        return_basis=return_basis,
        context="custom_factors.compute_custom_factors",
    )
    sub = frame[frame["date"] <= as_of]
    if len(sub) < 60:
        return {}
    nav = sub["nav"].values.astype(float)
    result: dict[str, float] = {}
    for name, (func, _dir) in CUSTOM_FACTORS.items():
        try:
            val = func(nav)
            if np.isfinite(val):
                result[name] = float(val)
        except Exception as e:
            log.debug("因子 %s 计算异常: %s", name, e)
    return result


# ── IC 测试 ──────────────────────────────────────────────────────────────


def test_factor_ic(
    nav_data: dict[str, pd.DataFrame],
    segments: list[dict],
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> dict[str, dict]:
    """对所有自定义因子跑IC测试。"""
    # 预计算
    precomputed = []
    for seg in segments:
        raw = {}
        fwd = {}
        for code, df in nav_data.items():
            f = compute_custom_factors(
                df,
                seg["start"],
                return_basis=return_basis,
            )
            if not f:
                continue
            ret = get_period_return(
                df,
                pd.Timestamp(seg["start"]) + pd.Timedelta(days=1),
                pd.Timestamp(seg["end"]),
                return_basis=return_basis,
            )
            if ret is None:
                continue
            raw[code] = f
            fwd[code] = ret
        if len(raw) >= 10:
            precomputed.append({"regime": seg["regime"], "raw": raw, "fwd": fwd})

    # IC计算
    results: dict[str, dict] = {}
    for fname in CUSTOM_FACTORS:
        all_ics = []
        ics_by_r: dict[str, list[float]] = {"bull": [], "neutral": [], "bear": []}
        for pc in precomputed:
            codes_common = [c for c in pc["raw"] if fname in pc["raw"][c] and c in pc["fwd"]]
            if len(codes_common) < 10:
                continue
            _func, direction = CUSTOM_FACTORS[fname]
            vals = [direction * pc["raw"][c].get(fname, 0) for c in codes_common]
            rets = [pc["fwd"][c] for c in codes_common]
            ic = compute_ic(vals, rets)
            if not np.isfinite(ic):
                continue
            all_ics.append(ic)
            ics_by_r[pc["regime"]].append(ic)

        if len(all_ics) < 3:
            results[fname] = {"mean_ic": 0, "icir": 0, "positive_pct": 0, "n_segments": 0}
            continue

        arr = np.array(all_ics)
        results[fname] = {
            "mean_ic": float(arr.mean()),
            "icir": float(arr.mean() / arr.std()) if arr.std() > 1e-10 else 0.0,
            "positive_pct": float((arr > 0).mean()),
            "n_segments": len(all_ics),
            "bull_ic": float(np.mean(ics_by_r["bull"])) if ics_by_r["bull"] else 0,
            "neutral_ic": float(np.mean(ics_by_r["neutral"])) if ics_by_r["neutral"] else 0,
            "bear_ic": float(np.mean(ics_by_r["bear"])) if ics_by_r["bear"] else 0,
        }
    return results


def load_existing_factor_results() -> dict[str, float]:
    """Load only a versioned research run for comparison.

    The unversioned result is a legacy artifact and must not be compared with
    a new research run as if both used the same contract.
    """
    import json

    run_root = _ROOT / "results" / "research_runs"
    candidates = sorted(
        run_root.glob("*/weight_optimization.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    ) if run_root.exists() else []
    path = next(
        (
            candidate
            for candidate in candidates
            if candidate.is_file()
            and candidate.parent.joinpath("run_manifest.json").is_file()
        ),
        None,
    )
    if path is None:
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    diag = data.get("factor_diagnosis", {})
    return {f: d.get("mean_ic", 0) for f, d in diag.items()}


def main() -> None:
    parser = argparse.ArgumentParser(description="自定义因子挖掘")
    parser.add_argument("--min-nav", type=int, default=252, help="最少NAV天数")
    args = parser.parse_args()

    if args.min_nav < 60:
        log.error("min_nav 必须 >= 60, got %d", args.min_nav)
        sys.exit(1)

    log.info("加载数据 (min_nav=%d)...", args.min_nav)
    nav_data = load_nav_data(
        args.min_nav,
        return_basis=DEFAULT_RETURN_BASIS,
    )
    segments = build_segments()
    log.info("  基金: %d, 段: %d", len(nav_data), len(segments))

    if not nav_data:
        log.error("无基金数据")
        sys.exit(1)

    log.info("计算自定义因子IC...")
    results = test_factor_ic(
        nav_data,
        segments,
        return_basis=DEFAULT_RETURN_BASIS,
    )

    existing = load_existing_factor_results()

    all_factors: list[tuple[str, float, str]] = []
    for fname, d in sorted(results.items(), key=lambda x: x[1].get("mean_ic", 0), reverse=True):
        all_factors.append((fname, d["mean_ic"], "自定义"))
    for fname, ic in sorted(existing.items(), key=lambda x: x[1], reverse=True):
        all_factors.append((fname, ic, "已有"))
    all_factors.sort(key=lambda x: abs(x[1]), reverse=True)

    log.info("\n%s", "=" * 80)
    log.info("  因子IC排名（自定义 vs 已有）")
    log.info("%s", "=" * 80)
    log.info("  %-28s %8s %7s %6s %3s %7s %7s %7s %5s",
             "因子", "IC", "ICIR", "正IC%", "段", "牛", "中", "熊", "来源")
    log.info("  %s", "─" * 85)

    for fname, ic, source in all_factors:
        if source == "自定义":
            d = results[fname]
            marker = " ***" if d["mean_ic"] > 0.03 and d["positive_pct"] > 0.6 else (" **" if d["mean_ic"] > 0.02 else "")
            log.info("  %-28s %+8.4f %7.2f %5.0f%% %3d %+7.4f %+7.4f %+7.4f %5s%s",
                     fname, d["mean_ic"], d["icir"], d["positive_pct"] * 100, d["n_segments"],
                     d.get("bull_ic", 0), d.get("neutral_ic", 0), d.get("bear_ic", 0), "自定义", marker)
        else:
            log.info("  %-28s %+8.4f %7s %6s %3s %7s %7s %7s %5s",
                     fname, ic, "", "", "", "", "", "", "已有")

    best_existing_ic = max(existing.values()) if existing else 0
    better = [(f, d) for f, d in results.items() if d["mean_ic"] > best_existing_ic]
    if better:
        log.info("\n%s", "=" * 80)
        log.info("  超越已有最强因子（IC>%.4f）的自定义因子：", best_existing_ic)
        log.info("%s", "=" * 80)
        for f, d in sorted(better, key=lambda x: x[1]["mean_ic"], reverse=True):
            log.info("  %-28s IC=%+.4f ICIR=%.2f 正IC率=%.0f%%", f, d["mean_ic"], d["icir"], d["positive_pct"])
    else:
        log.info("\n未超越已有最强因子（IC=%.4f），但可作为组合补充。", best_existing_ic)

    useful = [(f, d) for f, d in results.items() if d["mean_ic"] > 0.01 and d["positive_pct"] > 0.5]
    if useful:
        log.info("\n可用因子（IC>0.01 且正IC率>50%%）：")
        for f, d in sorted(useful, key=lambda x: x[1]["mean_ic"], reverse=True):
            log.info("  %-28s IC=%+.4f ICIR=%.2f", f, d["mean_ic"], d["icir"])


if __name__ == "__main__":
    main()
