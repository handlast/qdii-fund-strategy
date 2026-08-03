"""分regime IC测试：验证牛熊检测接入IC框架。

用法：
    python scripts/regime_ic_test.py
    python scripts/regime_ic_test.py --pool policy --forward 20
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

from core.config import DATA_DIR
from core.factor_utils import NAV_DIR, compute_nav_factors, load_universe
from core.ic_engine import compute_panel_ic_by_regime
from core.regime import load_regimes, validate_regimes

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description="分regime IC测试")
    parser.add_argument("--pool", default="all", choices=["policy", "qdii", "all"])
    parser.add_argument("--forward", type=int, default=20)
    parser.add_argument("--min-nav", type=int, default=252)
    parser.add_argument("--top", type=int, default=10, help="展示top因子数")
    args = parser.parse_args()

    # 1. 加载regime
    log.info("加载regime...")
    regimes = load_regimes()
    validate_regimes(regimes)

    # 2. 加载基金池
    universe = load_universe()
    pool_codes = (
        list(universe.keys()) if args.pool == "all"
        else [c for c, p in universe.items() if p == args.pool]
    )

    nav_data: dict[str, pd.DataFrame] = {}
    for code in pool_codes:
        f = NAV_DIR / f"{code}.csv"
        if f.exists():
            try:
                df = pd.read_csv(f, parse_dates=["date"]).sort_values("date")
                if len(df) >= args.min_nav:
                    nav_data[code] = df
            except Exception:
                continue

    if not nav_data:
        log.error("无基金数据")
        sys.exit(1)

    frames = {c: df.set_index("date")["nav"] for c, df in nav_data.items()}
    nav_wide = pd.DataFrame(frames).sort_index().ffill()

    dates = nav_wide.index
    monthly = dates.to_period("M").unique()
    monthly_dates: list[pd.Timestamp] = []
    for period in monthly:
        mask = dates.to_period("M") == period
        if mask.any():
            monthly_dates.append(dates[mask][-1])
    start = nav_wide.index[args.min_nav] if args.min_nav < len(nav_wide) else nav_wide.index[0]
    monthly_dates = [d for d in monthly_dates if d >= start]

    log.info("基金: %d, 月截面: %d", len(nav_data), len(monthly_dates))

    # 3. 计算NAV因子面板
    log.info("计算因子面板...")
    nav_factor_names = list(compute_nav_factors(np.ones(300)).keys())

    all_panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {
        f: {} for f in nav_factor_names
    }

    for dt in monthly_dates:
        for code, df in nav_data.items():
            mask = df["date"] <= dt
            if mask.sum() < args.min_nav:
                continue
            as_of = int(mask.sum()) - 1
            factors = compute_nav_factors(df["nav"].values[:as_of + 1].astype(float))
            for fname, val in factors.items():
                if fname in all_panels:
                    all_panels[fname].setdefault(dt, {})[code] = val

    # 4. 分regime IC
    log.info("\n分regime IC测试 (forward=%d)...", args.forward)
    log.info("=" * 90)

    results: list[dict] = []
    for fname in nav_factor_names:
        panels = all_panels.get(fname, {})
        if not panels:
            continue
        direction = 1  # NAV因子方向已在factor_utils定义，这里简化用1

        regime_ics = compute_panel_ic_by_regime(
            panels, nav_wide, direction, regimes,
            forward_days=args.forward, min_periods=3,
        )

        row = {"factor": fname}
        for regime_name, ic_result in regime_ics.items():
            if ic_result:
                row[f"{regime_name}_ic"] = ic_result["mean_ic"]
                row[f"{regime_name}_icir"] = ic_result["icir"]
                row[f"{regime_name}_n"] = ic_result["n_periods"]
            else:
                row[f"{regime_name}_ic"] = 0.0
                row[f"{regime_name}_icir"] = 0.0
                row[f"{regime_name}_n"] = 0
        results.append(row)

    # 5. 展示
    results.sort(key=lambda x: abs(x.get("all_ic", 0)), reverse=True)

    header = f"  {'因子':<24s} {'整体IC':>8s} {'牛IC':>8s} {'熊IC':>8s} {'震荡IC':>8s} {'整体n':>5s} {'牛n':>4s} {'熊n':>4s} {'震荡n':>4s}"
    print(f"\n{header}")
    print(f"  {'─' * 85}")

    for r in results[:args.top]:
        print(f"  {r['factor']:<24s} "
              f"{r['all_ic']:>+8.4f} "
              f"{r['bull_ic']:>+8.4f} "
              f"{r['bear_ic']:>+8.4f} "
              f"{r['neutral_ic']:>+8.4f} "
              f"{r['all_n']:>5d} "
              f"{r['bull_n']:>4d} "
              f"{r['bear_n']:>4d} "
              f"{r['neutral_n']:>4d}")

    # 6. 汇总
    log.info("\n%s", "=" * 90)
    log.info("Regime IC对比:")
    for regime in ["all", "bull", "bear", "neutral"]:
        ics = [r[f"{regime}_ic"] for r in results if r[f"{regime}_n"] > 0]
        if ics:
            arr = np.array(ics)
            log.info("  %-8s: 平均|IC|=%.4f, 正IC因子=%d/%d",
                     regime, np.mean(np.abs(arr)), (arr > 0).sum(), len(arr))


if __name__ == "__main__":
    main()
