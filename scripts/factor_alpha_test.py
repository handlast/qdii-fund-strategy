"""因子Alpha回测：分析各因子IC、组合效果、分年度稳定性。

用法: python scripts/factor_alpha_test.py
"""

import argparse
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

NAV_DIR = _ROOT / "data" / "historical" / "nav"

from scripts._backtest_common import (
    DEFAULT_RETURN_BASIS,
    get_monthly_return as shared_get_monthly_return,
    load_nav_frames_strict,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)


def get_monthly_return(
    nav_df: pd.DataFrame,
    year: int,
    month: int,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> float | None:
    return shared_get_monthly_return(
        nav_df,
        year,
        month,
        return_basis=return_basis,
    )


def load_all() -> pd.DataFrame:
    """加载所有因子 + NAV收益，返回完整面板。"""
    rf = pd.read_csv(_ROOT / "data" / "historical" / "fund_report_factors_monthly.csv", dtype={"fund_code": str})
    rf["fund_code"] = rf["fund_code"].str.zfill(6)

    ef = pd.read_csv(_ROOT / "data" / "historical" / "extra_factors.csv", dtype={"fund_code": str})
    ef["fund_code"] = ef["fund_code"].str.zfill(6)

    pf = pd.read_csv(_ROOT / "data" / "historical" / "fund_policy_factors_monthly.csv", dtype={"fund_code": str})
    pf["fund_code"] = pf["fund_code"].str.zfill(6)

    nav_data, rejected = load_nav_frames_strict(
        nav_dir=NAV_DIR,
        min_days=60,
        return_basis=DEFAULT_RETURN_BASIS,
    )
    if rejected:
        log.warning("nav_contract_rejected: %d NAV files excluded", len(rejected))

    log.info("研报因子: %d月, %d基金", rf["month"].nunique(), rf["fund_code"].nunique())
    log.info("Extra因子: %d基金", ef["fund_code"].nunique())
    log.info("政策因子: %d月, %d基金", pf["month"].nunique(), pf["fund_code"].nunique())
    log.info("NAV: %d基金", len(nav_data))

    rows = []
    for _, row in rf.iterrows():
        month = str(row["month"])
        code = row["fund_code"]
        if code not in nav_data:
            continue
        parts = month.split("-")
        y, m = int(parts[0]), int(parts[1])
        cur_ret = get_monthly_return(
            nav_data[code],
            y,
            m,
            return_basis=DEFAULT_RETURN_BASIS,
        )
        if cur_ret is None:
            continue

        erow = ef[ef["fund_code"] == code]
        prow = pf[(pf["month"] == month) & (pf["fund_code"] == code)]

        rows.append({
            "month": month, "code": code, "fwd_ret": cur_ret,
            "report_composite": float(row.get("report_composite", 0) or 0),
            "report_signal": float(row.get("report_avg_signal", 0) or 0),
            "report_eps": float(row.get("report_eps_revision_pct", 0) or 0),
            "report_30d": float(row.get("report_recent_30d", 0) or 0),
            "mgr_tenure": float(erow["manager_tenure_days"].values[0]) if len(erow) > 0 else 0,
            "avg_rating": float(erow["avg_rating"].values[0]) if len(erow) > 0 else 0,
            "fee_rate": float(erow["fee_rate"].values[0]) if len(erow) > 0 else 0,
            "policy_factor": float(prow["policy_factor"].values[0]) if len(prow) > 0 else 0.0,
            "policy_match": float(prow["policy_sector_match"].values[0]) if len(prow) > 0 else 0.0,
        })

    return pd.DataFrame(rows)


def test_single_factors(panel: pd.DataFrame) -> None:
    all_factors = [
        ("report_composite", "研报综合分"),
        ("report_signal", "研报信号均值"),
        ("report_eps", "EPS上调%"),
        ("report_30d", "近30天研报数"),
        ("mgr_tenure", "经理任职天数"),
        ("avg_rating", "平均评级"),
        ("fee_rate", "费率"),
        ("policy_factor", "政策敏感度"),
    ]

    log.info("\n%s", "=" * 70)
    log.info("  单因子IC分析 (当月收益, Spearman Rank)")
    log.info("%s", "=" * 70)
    log.info("%-22s %8s %8s %6s %4s %-20s", "因子", "IC", "p值", "样本", "显著", "含义")
    log.info("%s", "─" * 70)

    for fname, desc in all_factors:
        sub = panel[panel[fname] != 0] if fname == "policy_factor" else panel
        if len(sub) < 10:
            log.info("%-22s %8s %8s %6d %4s %-20s", fname, "N/A", "", len(sub), "", desc)
            continue
        ic, pval = spearmanr(sub[fname], sub["fwd_ret"])
        sig = "***" if pval < 0.001 else "**" if pval < 0.01 else "*" if pval < 0.05 else ""
        log.info("%-22s %+8.4f %8.4f %6d %4s %-20s", fname, ic, pval, len(sub), sig, desc)


def test_combos(panel: pd.DataFrame) -> None:
    combos = [
        ("report_composite", ["report_composite"]),
        ("report + rating", ["report_composite", "avg_rating"]),
        ("report + rating + tenure", ["report_composite", "avg_rating", "mgr_tenure"]),
        ("report + rating + fee", ["report_composite", "avg_rating", "fee_rate"]),
        ("全部6因子", ["report_composite", "avg_rating", "mgr_tenure", "fee_rate", "report_eps", "report_30d"]),
    ]

    log.info("\n%s", "=" * 70)
    log.info("  组合因子IC (z-score标准化)")
    log.info("%s", "=" * 70)
    log.info("%-30s %8s %8s %8s", "组合", "等权IC", "IC加权", "Q5-Q1")
    log.info("%s", "─" * 60)

    for name, factors in combos:
        sub = panel.copy()
        for f in factors:
            v = sub[f]
            sub[f"{f}_z"] = (v - v.mean()) / (v.std() + 1e-8)

        sub["combo"] = sub[[f"{f}_z" for f in factors]].mean(axis=1)
        ic_eq, _ = spearmanr(sub["combo"], sub["fwd_ret"])

        ics = {}
        for f in factors:
            ics[f], _ = spearmanr(sub[f], sub["fwd_ret"])
        total_abs = sum(abs(v) for v in ics.values()) or 1
        sub["combo_icw"] = sum(ics[f] / total_abs * sub[f"{f}_z"] for f in factors)
        ic_icw, _ = spearmanr(sub["combo_icw"], sub["fwd_ret"])

        sub["g"] = pd.qcut(sub["combo_icw"], 5, labels=False, duplicates="drop")
        q5 = sub[sub["g"] == 4]["fwd_ret"].mean()
        q1 = sub[sub["g"] == 0]["fwd_ret"].mean()
        spread = q5 - q1

        log.info("%-30s %+8.4f %+8.4f %+8.4f", name, ic_eq, ic_icw, spread)


def test_yearly_stability(panel: pd.DataFrame) -> None:
    log.info("\n%s", "=" * 70)
    log.info("  report_composite 分年度IC稳定性")
    log.info("%s", "=" * 70)

    panel = panel.copy()
    panel["year"] = panel["month"].str[:4]
    for year in sorted(panel["year"].unique()):
        sub = panel[panel["year"] == year]
        if len(sub) < 30:
            continue
        ic, pval = spearmanr(sub["report_composite"], sub["fwd_ret"])
        sig = "*" if pval < 0.05 else ""
        bar = "#" * int(abs(ic) * 200)
        log.info("  %s: IC=%+7.4f (p=%.3f) n=%5d %s %s", year, ic, pval, len(sub), sig, bar)


def test_policy_factor(panel: pd.DataFrame) -> None:
    log.info("\n%s", "=" * 70)
    log.info("  政策因子分析")
    log.info("%s", "=" * 70)

    pf_sub = panel[panel["policy_factor"] > 0]
    if len(pf_sub) < 3:
        log.info("  样本不足 (%d行)", len(pf_sub))
        return

    ic, pval = spearmanr(pf_sub["policy_factor"], pf_sub["fwd_ret"])
    log.info("  政策因子IC: %+.4f (p=%.4f), n=%d", ic, pval, len(pf_sub))

    matched_ret = pf_sub["fwd_ret"].mean()
    unmatched_ret = panel[panel["policy_factor"] == 0]["fwd_ret"].mean()
    log.info("  有匹配基金收益: %+.4f", matched_ret)
    log.info("  无匹配基金收益: %+.4f", unmatched_ret)
    log.info("  超额: %+.4f", matched_ret - unmatched_ret)

    pf_sub = pf_sub.copy()
    pf_sub["g"] = pd.cut(pf_sub["policy_factor"], bins=[-0.01, 0.01, 5, 15, 100],
                          labels=["零", "低", "中", "高"])
    for g in ["零", "低", "中", "高"]:
        gs = pf_sub[pf_sub["g"] == g]
        if len(gs) > 0:
            log.info("  %s: ret=%+.4f n=%d", g, gs["fwd_ret"].mean(), len(gs))


def test_factor_construction(panel: pd.DataFrame) -> None:
    """展示因子构造逻辑。"""
    log.info("\n%s", "=" * 70)
    log.info("  因子构造逻辑")
    log.info("%s", "=" * 70)
    log.info("  政策因子 = composite × deep_match")
    log.info("  研报因子 = report_composite = avg_signal × (1 + consensus/10) × (1 + cover_brokers/10)")

    log.info("  研报因子各层贡献:")
    for _, row in panel.head(5).iterrows():
        log.info("    %s composite=%.4f signal=%.4f eps=%.1f%% 30d=%.0f",
                 row["code"], row["report_composite"], row["report_signal"],
                 row["report_eps"], row["report_30d"])


def main() -> None:
    argparse.ArgumentParser(description="因子 Alpha/IC 研究").parse_args()
    log.info("加载数据...")
    panel = load_all()
    if panel.empty:
        log.error("无数据")
        return
    log.info("\n面板: %d行, %d月, %d基金", len(panel), panel["month"].nunique(), panel["code"].nunique())

    test_factor_construction(panel)
    test_single_factors(panel)
    test_combos(panel)
    test_yearly_stability(panel)
    test_policy_factor(panel)


if __name__ == "__main__":
    main()
