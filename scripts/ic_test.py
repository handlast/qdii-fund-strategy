"""IC显著性检验脚本 — 供前端 WebSocket 任务调用。

用法：
    python scripts/ic_test.py --factors sharpe,calmar --method newey_west --alpha 0.10
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.factor_utils import load_nav_data
from core.ic_engine import (
    IC_METHODS,
    build_monthly_dates,
    build_nav_factor_panels,
    compute_panel_ic_multi,
)
from core.ic_significance import batch_test_factors

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger("ic_test")

IC_OUT_DIR = DATA_DIR / "factor" / "ic"
IC_STATUS_FILE = IC_OUT_DIR / "ic_test_status.json"


def _load_ic_status() -> dict:
    if IC_STATUS_FILE.exists():
        try:
            return json.loads(IC_STATUS_FILE.read_text("utf-8"))
        except Exception:
            pass
    return {}


def _save_ic_status(status: dict) -> None:
    IC_OUT_DIR.mkdir(parents=True, exist_ok=True)
    IC_STATUS_FILE.write_text(json.dumps(status, ensure_ascii=False, indent=2), "utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="IC显著性检验")
    parser.add_argument("--factors", type=str, default="", help="因子名列表(逗号分隔), 空=全部")
    parser.add_argument("--method", type=str, default="newey_west", help="检验方法")
    parser.add_argument("--alpha", type=float, default=0.10, help="显著性水平")
    parser.add_argument("--max-funds", type=int, default=100, help="最大基金数")
    parser.add_argument("--forward-days", type=int, default=20, help="前瞻天数")
    args = parser.parse_args()

    # 解析因子列表
    requested = [f.strip() for f in args.factors.split(",") if f.strip()]

    # 加载缓存
    from core.factor_cache import get_cache
    cache = get_cache()
    cached_panels = cache.get_all()
    using_cache = bool(cached_panels) and not cache.is_stale()

    if using_cache:
        all_panels_raw = cached_panels
        direction_map_raw = {
            fn: cache._meta.get(fn, {}).get("direction", 1)
            for fn in all_panels_raw
        }
        print(f"缓存命中: {len(all_panels_raw)} 因子", flush=True)
    else:
        print("缓存未命中, 重新计算...", flush=True)
        nav_data = load_nav_data(min_len=60, max_funds=args.max_funds)
        if len(nav_data) < 10:
            print(f"ERROR: 基金数不足: {len(nav_data)}")
            sys.exit(1)
        frames = {c: df.set_index("date")["nav"] for c, df in nav_data.items()}
        nav_wide = pd.DataFrame(frames).sort_index().ffill()
        monthly_dates = build_monthly_dates(nav_wide, min_nav=252)
        all_panels_raw, direction_map_raw = build_nav_factor_panels(nav_data, monthly_dates)

    # 过滤到请求的因子
    if requested:
        all_panels_raw = {k: v for k, v in all_panels_raw.items() if k in requested}
    if not all_panels_raw:
        print("ERROR: 无匹配因子")
        sys.exit(1)

    # 构建 NAV 宽表
    nav_data2 = load_nav_data(min_len=60, max_funds=args.max_funds)
    frames2 = {c: df.set_index("date")["nav"] for c, df in nav_data2.items()}
    nav_wide = pd.DataFrame(frames2).sort_index().ffill()

    # 缓存格式转换
    all_panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {}
    for fname, panel in all_panels_raw.items():
        converted: dict[pd.Timestamp, dict[str, float]] = {}
        for dt_str, funds in panel.items():
            try:
                converted[pd.Timestamp(dt_str)] = funds
            except Exception:
                continue
        if converted:
            all_panels[fname] = converted

    # 计算 IC 序列
    factor_ics: dict[str, list[float]] = {}
    method_key = args.method if args.method in IC_METHODS else "spearman"
    n_total = len(all_panels)

    for i, (fname, panels) in enumerate(all_panels.items(), 1):
        print(f"IC {i}/{n_total} {fname}", flush=True)
        direction = direction_map_raw.get(fname, 1)
        result = compute_panel_ic_multi(
            panels, nav_wide, direction, args.forward_days,
            min_periods=3, return_series=True,
        )
        entry = result.get(method_key)
        if entry and entry.get("ic_series"):
            factor_ics[fname] = entry["ic_series"]

    if not factor_ics:
        print("ERROR: 无有效IC序列")
        sys.exit(1)

    # 显著性检验
    print(f"检验 {len(factor_ics)} 因子...", flush=True)
    results = batch_test_factors(factor_ics, method=args.method, alpha=args.alpha)

    # 持久化
    status = _load_ic_status()
    now = datetime.now().isoformat(timespec="seconds")
    for fname, r in results.items():
        status[fname] = {
            "verdict": r.get("verdict", "fail"),
            "mean_ic": r.get("mean_ic"),
            "t_stat": r.get("t_stat"),
            "p_value": r.get("p_value"),
            "adjusted_p": r.get("adjusted_p"),
            "fdr_significant": r.get("fdr_significant"),
            "n_periods": r.get("n_periods"),
            "method": args.method,
            "alpha": args.alpha,
            "tested_at": now,
        }
    _save_ic_status(status)

    # 统计
    tested = len(results)
    passed = sum(1 for r in results.values() if r.get("verdict") == "pass" and r.get("fdr_significant", True))
    print(f"完成: {tested} 检验, {passed} 通过, {tested - passed} 未通过", flush=True)


if __name__ == "__main__":
    main()
