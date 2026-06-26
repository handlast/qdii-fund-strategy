"""宏观压力测试沙箱：验证动态权重引擎在历史极端环境下的避险能力。

用法：
    python tools/macro_backtest_sandbox.py          # 全量测试
    python tools/macro_backtest_sandbox.py --quick  # 跳过 FRED 历史拉取，只跑离线测试
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import unittest.mock
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(_ROOT / "_libs"))

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from tools.macro_monitor import (
    FRED_SERIES,
    get_dynamic_weights,
    classify_manager_importance,
    optimize_portfolio,
    shadow_match_score,
    _get_xly_live_names,
    _XLY_LIVE_NAMES,
    _XLY_FETCHED,
)

# ══════════════════════════════════════════════════════════════════════════════
# Module 1: 宏观历史切片引擎
# ══════════════════════════════════════════════════════════════════════════════

def fetch_fred_history(series_id: str, years: int = 10) -> pd.DataFrame:
    """直接用 pandas_datareader 拉 FRED 历史数据，不走 cached_df。"""
    from pandas_datareader.data import DataReader
    end = datetime.now()
    start = end - timedelta(days=years * 365)
    print(f"  拉取 {series_id} ({start.date()} ~ {end.date()})...")
    df = DataReader(series_id, "fred", start, end)
    if df is None or df.empty:
        return pd.DataFrame()
    df = df.reset_index()
    df.columns = ["date", "value"]
    df["date"] = pd.to_datetime(df["date"])
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    return df.dropna().sort_values("date").reset_index(drop=True)


def find_extreme_periods(
    vix: pd.DataFrame,
    dxy: pd.DataFrame,
    dgs10: pd.DataFrame,
    hy_spread: pd.DataFrame,
    vix_threshold: float = 25.0,
    dxy_momentum_threshold: float = 0.0,
) -> list[dict[str, object]]:
    """扫描历史极端时期：VIX > 25 且 DXY 22日动量为正。"""
    # 合并数据
    merged = vix.rename(columns={"value": "vix"}).merge(
        dxy.rename(columns={"value": "dxy"}), on="date", how="inner"
    ).merge(
        dgs10.rename(columns={"value": "dgs10"}), on="date", how="inner"
    ).merge(
        hy_spread.rename(columns={"value": "hy_spread"}), on="date", how="inner"
    )
    merged = merged.sort_values("date").reset_index(drop=True)

    if len(merged) < 22:
        return []

    # 计算 DXY 22日动量
    merged["dxy_momentum"] = merged["dxy"].pct_change(22)

    # 标记极端日
    merged["extreme"] = (merged["vix"] > vix_threshold) & (merged["dxy_momentum"] > dxy_momentum_threshold)

    # 合并连续极端日为时期
    periods: list[dict[str, object]] = []
    in_period = False
    start_idx = 0
    for i, row in merged.iterrows():
        if row["extreme"] and not in_period:
            in_period = True
            start_idx = i
        elif not row["extreme"] and in_period:
            in_period = False
            period_data = merged.loc[start_idx:i - 1]
            periods.append({
                "start": str(period_data.iloc[0]["date"].date()),
                "end": str(period_data.iloc[-1]["date"].date()),
                "peak_vix": float(period_data["vix"].max()),
                "peak_dxy_mom": float(period_data["dxy_momentum"].max()),
                "avg_dgs10": float(period_data["dgs10"].mean()),
                "avg_hy_spread": float(period_data["hy_spread"].mean()),
                "days": len(period_data),
            })

    # 处理结尾仍在极端期的情况
    if in_period:
        period_data = merged.loc[start_idx:]
        periods.append({
            "start": str(period_data.iloc[0]["date"].date()),
            "end": str(period_data.iloc[-1]["date"].date()),
            "peak_vix": float(period_data["vix"].max()),
            "peak_dxy_mom": float(period_data["dxy_momentum"].max()),
            "avg_dgs10": float(period_data["dgs10"].mean()),
            "avg_hy_spread": float(period_data["hy_spread"].mean()),
            "days": len(period_data),
        })

    return periods


def build_macro_snapshot(
    vix: pd.DataFrame,
    dxy: pd.DataFrame,
    dgs10: pd.DataFrame,
    hy_spread: pd.DataFrame,
    target_date: str,
) -> dict[str, pd.DataFrame]:
    """为指定日期构造 macro_data 字典（截取该日之前 120 天数据）。"""
    td = pd.Timestamp(target_date)
    snapshot: dict[str, pd.DataFrame] = {}
    for series_id, df in [("VIXCLS", vix), ("DTWEXBGS", dxy), ("DGS10", dgs10), ("BAMLH0A0HYM2", hy_spread)]:
        subset = df[df["date"] <= td].tail(120).copy()
        if not subset.empty:
            snapshot[series_id] = subset.reset_index(drop=True)
    return snapshot


# ══════════════════════════════════════════════════════════════════════════════
# Module 2: 动态权重验证
# ══════════════════════════════════════════════════════════════════════════════

def test_dynamic_weights(
    periods: list[dict[str, object]],
    vix: pd.DataFrame,
    dxy: pd.DataFrame,
    dgs10: pd.DataFrame,
    hy_spread: pd.DataFrame,
) -> list[dict[str, object]]:
    """验证 get_dynamic_weights 在极端时期是否正确调权。"""
    # 基准权重
    base_active = get_dynamic_weights("主动型")
    base_theme = get_dynamic_weights("主题型")

    results: list[dict[str, object]] = []
    for period in periods:
        start = str(period["start"])
        snapshot = build_macro_snapshot(vix, dxy, dgs10, hy_spread, start)
        if not snapshot or "VIXCLS" not in snapshot:
            continue

        vix_val = float(snapshot["VIXCLS"].iloc[-1]["value"])
        dgs10_val = float(snapshot["DGS10"].iloc[-1]["value"]) if "DGS10" in snapshot else 0.0

        w_active = get_dynamic_weights("主动型", snapshot)
        w_theme = get_dynamic_weights("主题型", snapshot)

        # 断言：VIX > 25 时回撤权重提升
        dd_boost_active = w_active["max_drawdown"] - base_active["max_drawdown"]
        dd_boost_theme = w_theme["max_drawdown"] - base_theme["max_drawdown"]

        # 断言：DGS10 > 4.5% 时任期权重提升
        tenure_boost_active = w_active["mgr_tenure"] - base_active["mgr_tenure"]

        test_pass = True
        failures: list[str] = []

        if vix_val > 25:
            if dd_boost_active < 0.06:
                test_pass = False
                failures.append(f"主动型回撤权重未充分提升: +{dd_boost_active:.2%} (期望≥+6%)")
            if dd_boost_theme < 0.06:
                test_pass = False
                failures.append(f"主题型回撤权重未充分提升: +{dd_boost_theme:.2%} (期望≥+6%)")

        if dgs10_val > 4.5:
            if tenure_boost_active < 0.05:
                test_pass = False
                failures.append(f"主动型任期权重未充分提升: +{tenure_boost_active:.2%} (期望≥+5%)")

        results.append({
            "period": f"{period['start']} ~ {period['end']}",
            "days": period["days"],
            "vix": round(vix_val, 2),
            "dgs10": round(dgs10_val, 2),
            "peak_vix": period["peak_vix"],
            "active_before": {k: round(v, 3) for k, v in base_active.items()},
            "active_after": {k: round(v, 3) for k, v in w_active.items()},
            "theme_after": {k: round(v, 3) for k, v in w_theme.items()},
            "dd_boost_active": round(dd_boost_active, 3),
            "dd_boost_theme": round(dd_boost_theme, 3),
            "tenure_boost_active": round(tenure_boost_active, 3),
            "pass": test_pass,
            "failures": failures,
        })

        status = "\033[1;32mPASS\033[0m" if test_pass else "\033[1;31mFAIL\033[0m"
        print(f"  {period['start']}~{period['end']} ({period['days']}天) "
              f"VIX={vix_val:.1f} DGS10={dgs10_val:.2f}% "
              f"DD↑{dd_boost_active:+.2%} Tenure↑{tenure_boost_active:+.2%} [{status}]")

    return results


# ══════════════════════════════════════════════════════════════════════════════
# Module 3: XLY Fallback 离线测试
# ══════════════════════════════════════════════════════════════════════════════

def test_xly_fallback() -> dict[str, object]:
    """模拟离线状态，验证 XLY 影子匹配不崩溃。"""
    import tools.macro_monitor as mm

    # 保存原始状态
    orig_live = mm._XLY_LIVE_NAMES
    orig_fetched = mm._XLY_FETCHED

    try:
        # 重置为离线状态
        mm._XLY_LIVE_NAMES = None
        mm._XLY_FETCHED = False

        # Mock fetch_xly_holdings_live 返回 None（模拟离线）
        with unittest.mock.patch.object(mm, "fetch_xly_holdings_live", return_value=None):
            # 调用 _get_xly_live_names → 应返回空列表
            names = _get_xly_live_names()
            assert isinstance(names, list), f"期望 list，得到 {type(names)}"
            assert len(names) == 0, f"离线时应返回空列表，得到 {len(names)} 只"

            # 调用 shadow_match_score → 应正常工作（用硬编码别名）
            score, matched = shadow_match_score(["亚马逊", "Tesla", "贵州茅台"])
            assert score >= 2, f"期望匹配≥2，得到 {score}"
            assert len(matched) >= 2, f"期望匹配列表≥2，得到 {len(matched)}"

            # 空持仓不崩溃
            score0, matched0 = shadow_match_score([])
            assert score0 == 0
            assert matched0 == []

            # 无关联股票
            score1, matched1 = shadow_match_score(["贵州茅台", "招商银行", "宁德时代"])
            assert score1 == 0

        print(f"  XLY Fallback: 匹配{score}只 ({', '.join(m.split('→')[1] for m in matched)})")
        return {"pass": True, "offline_score": score, "matched": matched}

    except Exception as exc:
        print(f"  XLY Fallback: FAIL - {exc}")
        return {"pass": False, "error": str(exc)}

    finally:
        # 恢复原始状态
        mm._XLY_LIVE_NAMES = orig_live
        mm._XLY_FETCHED = orig_fetched


# ══════════════════════════════════════════════════════════════════════════════
# Module 4: pypfopt 冲突死锁测试
# ══════════════════════════════════════════════════════════════════════════════

def _generate_tech_nav(codes: list[str], days: int = 252) -> dict[str, pd.DataFrame]:
    """生成纯科技基金的模拟 NAV 数据。"""
    np.random.seed(42)
    fund_data: dict[str, pd.DataFrame] = {}
    dates = pd.bdate_range(end=datetime.now(), periods=days)
    for code in codes:
        # 模拟科技基金：高波动、正漂移
        returns = np.random.normal(0.0005, 0.02, days)
        nav = 1.0 * np.cumprod(1 + returns)
        fund_data[code] = pd.DataFrame({"date": dates, "nav": nav})
    return fund_data


def test_pypfopt_degradation() -> dict[str, object]:
    """Mock max_sharpe 始终抛异常 → 断言触发 Equal Weight 降级。"""
    import tools.macro_monitor as mm
    from pypfopt import EfficientFrontier

    codes = ["000001", "000002", "000003"]
    fund_names = {"000001": "科技先锋基金", "000002": "科技互联网基金", "000003": "科技创新基金"}
    fund_data = _generate_tech_nav(codes)

    # Mock EfficientFrontier.max_sharpe 始终抛异常，模拟极端无解场景
    original_max_sharpe = EfficientFrontier.max_sharpe

    def _always_fail(self, **kwargs):  # type: ignore[no-untyped-def]
        raise RuntimeError("模拟优化无解")

    # 捕获 stdout
    old_stdout = sys.stdout
    sys.stdout = captured = io.StringIO()

    try:
        with unittest.mock.patch.object(EfficientFrontier, "max_sharpe", _always_fail):
            allocation = optimize_portfolio(fund_data, topup_amount=10000, dgs10_value=5.0, fund_names=fund_names)
    finally:
        sys.stdout = old_stdout

    output = captured.getvalue()

    # 验证
    has_degradation_warning = "降级" in output and "人工介入" in output
    is_non_empty = len(allocation) > 0
    is_equal_weight = False
    if is_non_empty:
        values = list(allocation.values())
        total = sum(values)
        if total > 0:
            ratios = [v / total for v in values]
            is_equal_weight = all(abs(r - 1.0 / len(ratios)) < 0.05 for r in ratios)

    test_pass = has_degradation_warning and is_non_empty and is_equal_weight

    if test_pass:
        print(f"  pypfopt 降级: PASS (Equal Weight {1/len(codes):.1%}×{len(codes)}, 黄字警告已触发)")
    else:
        print(f"  pypfopt 降级: FAIL (警告={has_degradation_warning}, 非空={is_non_empty}, 等权={is_equal_weight})")
        print(f"    stdout: {output[:300]}")

    return {
        "pass": test_pass,
        "equal_weight": round(1.0 / len(codes), 3),
        "warning_printed": has_degradation_warning,
        "allocation": allocation,
    }


def test_max_weight_cap() -> dict[str, object]:
    """验证单只基金权重不超过 40%：Mock clean_weights 返回极端权重 → 后置检查应截断。"""
    import tools.macro_monitor as mm
    from pypfopt import EfficientFrontier

    codes = ["000001", "000002", "000003"]
    fund_data = _generate_tech_nav(codes)

    # Mock max_sharpe 让它返回极端权重（80/20），模拟夏普率极端分化
    original_clean_weights = EfficientFrontier.clean_weights

    def _extreme_weights(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        return {"000001": 0.80, "000002": 0.10, "000003": 0.10}

    old_stdout = sys.stdout
    sys.stdout = captured = io.StringIO()

    try:
        with unittest.mock.patch.object(EfficientFrontier, "clean_weights", _extreme_weights):
            allocation = mm.optimize_portfolio(fund_data, topup_amount=10000)
    finally:
        sys.stdout = old_stdout

    output = captured.getvalue()

    # 验证：权重应被截断到 40% 以内
    if allocation:
        total = sum(allocation.values())
        ratios = {c: v / total for c, v in allocation.items()}
        max_ratio = max(ratios.values())
        has_cap_warning = "超限" in output or "超过上限" in output
        capped = max_ratio <= 0.41  # 允许微小浮点误差
    else:
        ratios = {}
        max_ratio = 0.0
        has_cap_warning = False
        capped = True  # 空分配也算通过

    test_pass = capped and has_cap_warning
    if test_pass:
        print(f"  权重上限截断: PASS (最大权重 {max_ratio:.1%}, 截断警告已触发)")
    else:
        print(f"  权重上限截断: FAIL (最大权重 {max_ratio:.1%}, 警告={has_cap_warning})")
        print(f"    stdout: {output[:300]}")

    return {
        "pass": test_pass,
        "max_ratio": round(max_ratio, 3),
        "cap_warning": has_cap_warning,
        "allocation": allocation,
    }


# ══════════════════════════════════════════════════════════════════════════════
# Module 5: 报告输出
# ══════════════════════════════════════════════════════════════════════════════

def save_report(
    extreme_periods: list[dict[str, object]],
    weight_tests: list[dict[str, object]],
    xly_result: dict[str, object],
    pypfopt_result: dict[str, object],
    output_path: Path,
) -> None:
    """生成 JSON 压力测试报告。"""
    all_pass = (
        all(t.get("pass", False) for t in weight_tests)
        and xly_result.get("pass", False)
        and pypfopt_result.get("pass", False)
    )

    report = {
        "run_time": datetime.now().isoformat(),
        "extreme_periods_found": len(extreme_periods),
        "extreme_periods": extreme_periods,
        "dynamic_weights_tests": weight_tests,
        "xly_fallback_test": xly_result,
        "pypfopt_degradation_test": pypfopt_result,
        "overall": "PASS" if all_pass else "FAIL",
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print(f"\n  报告已保存: {output_path}")


# ══════════════════════════════════════════════════════════════════════════════
# Main
# ══════════════════════════════════════════════════════════════════════════════

def main() -> None:
    parser = argparse.ArgumentParser(description="宏观压力测试沙箱")
    parser.add_argument("--quick", action="store_true", help="跳过 FRED 历史拉取，只跑离线测试")
    args = parser.parse_args()

    print("=" * 60)
    print("宏观压力测试沙箱")
    print("=" * 60)

    extreme_periods: list[dict[str, object]] = []
    weight_tests: list[dict[str, object]] = []

    if not args.quick:
        # ── Module 1: 拉取 FRED 10 年历史 ─────────────────────────────────────
        print("\n[1/5] 拉取 FRED 10 年历史数据...")
        vix = fetch_fred_history("VIXCLS", years=10)
        dxy = fetch_fred_history("DTWEXBGS", years=10)
        dgs10 = fetch_fred_history("DGS10", years=10)
        hy_spread = fetch_fred_history("BAMLH0A0HYM2", years=10)

        if vix.empty or dxy.empty:
            print("  ⚠ FRED 数据获取失败，跳过历史测试")
        else:
            print(f"  VIX: {len(vix)} 天, DXY: {len(dxy)} 天, DGS10: {len(dgs10)} 天, HY: {len(hy_spread)} 天")

            # ── 扫描极端时期 ──────────────────────────────────────────────────
            print("\n[2/5] 扫描极端宏观时期（VIX>25 且 DXY 22日动量为正）...")
            extreme_periods = find_extreme_periods(vix, dxy, dgs10, hy_spread)
            print(f"  发现 {len(extreme_periods)} 个极端时期:")
            for p in extreme_periods:
                print(f"    {p['start']} ~ {p['end']} ({p['days']}天) "
                      f"峰值VIX={p['peak_vix']:.1f} DXY动量={p['peak_dxy_mom']:.2%}")

            # ── Module 2: 动态权重验证 ────────────────────────────────────────
            print("\n[3/5] 验证动态权重引擎...")
            weight_tests = test_dynamic_weights(extreme_periods, vix, dxy, dgs10, hy_spread)
    else:
        print("\n[1/5] --quick 模式，跳过 FRED 历史拉取")
        print("[2/5] 跳过")
        print("[3/5] 跳过")

    # ── Module 3: XLY Fallback 测试 ──────────────────────────────────────────
    print("\n[4/5] XLY Fallback 离线测试...")
    xly_result = test_xly_fallback()

    # ── Module 4: pypfopt 降级测试 ───────────────────────────────────────────
    print("\n[5/6] pypfopt 冲突死锁测试...")
    pypfopt_result = test_pypfopt_degradation()

    print("\n[6/6] 单只基金权重上限测试...")
    max_weight_result = test_max_weight_cap()

    # ── Module 5: 保存报告 ───────────────────────────────────────────────────
    report_path = _ROOT / "tests" / "sandbox_stress_test_report.json"
    save_report(extreme_periods, weight_tests, xly_result, pypfopt_result, report_path)

    # ── 最终结果 ─────────────────────────────────────────────────────────────
    all_pass = (
        (not weight_tests or all(t.get("pass", False) for t in weight_tests))
        and xly_result.get("pass", False)
        and pypfopt_result.get("pass", False)
        and max_weight_result.get("pass", False)
    )

    print(f"\n{'=' * 60}")
    if all_pass:
        print("\033[1;32m[PASS] 压力测试全部通过\033[0m")
    else:
        print("\033[1;31m[FAIL] 存在失败项，请检查报告\033[0m")
    print(f"{'=' * 60}")

    sys.exit(0 if all_pass else 1)


if __name__ == "__main__":
    main()
