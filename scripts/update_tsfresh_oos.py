"""tsfresh OOS 月累积编排：增量 as-of 快照 -> tsfresh IC -> 逐因子 OOS IC -> 注册表刷新。

月累积机制（无未来函数，IS/OOS 分离）:
1. tsfresh_asof_snapshots.py --months 999 --reuse-snapshots
   - 复用已有 as-of 快照，只增量提取缺失月截面（如 2026-07-31）；
   - 重算全量 as-of 截面 IC（新快照的前瞻收益用现有 NAV，不用未来数据）。
2. factor_oos_ic.py
   - 逐因子 walk-forward OOS IC（train 窗口外推，OOS 月随新截面 +1）。
3. _register_factors.py
   - 刷新注册表：OOS>=6 个月的 tsfresh 因子置 candidate（研究级证据）。

用法:
    python scripts/update_tsfresh_oos.py                  # 三步全跑（有界 18 月窗口）
    python scripts/update_tsfresh_oos.py --months 24      # 指定快照窗口月数
    python scripts/update_tsfresh_oos.py --skip-snapshots # 复用已有快照+IC，只跑 OOS+注册
    python scripts/update_tsfresh_oos.py --skip-oos       # 只跑快照+IC 与注册（不动 OOS）

说明:
- 快照窗口有界（默认 18 个月，与 tsfresh_asof_snapshots 默认一致），避免
  --months 999 把窗口炸到全历史、重复提取 2002 年以来的旧截面。
- 新月份是否进入取决于前瞻窗口：月末 T 需要 NAV 覆盖到 T+forward（默认
  20 交易日），否则该月被无未来函数守卫排除，本次运行自动 no-op。
"""
from __future__ import annotations

import argparse
import json
import logging
import subprocess
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

log = logging.getLogger("update_tsfresh_oos")

SNAPSHOT_DIR = _ROOT / "data" / "factor" / "tsfresh" / "asof"
IC_DIR = _ROOT / "data" / "factor" / "tsfresh"
OOS_DIR = _ROOT / "data" / "factor" / "oos"
REGISTRY_FILE = _ROOT / "data" / "factor" / "registered_factors.json"


_LOG_HANDLE: object | None = None


def _run(step: str, cmd: list[str]) -> None:
    log.info("== %s ==", step)
    t0 = time.time()
    proc = subprocess.run(
        [sys.executable, *cmd], cwd=_ROOT,
        stdout=_LOG_HANDLE, stderr=subprocess.STDOUT if _LOG_HANDLE else None,
    )
    if proc.returncode != 0:
        raise SystemExit(f"步骤失败: {step} (exit={proc.returncode})")
    log.info("== %s 完成 (%.1f 分钟) ==", step, (time.time() - t0) / 60)


def _latest(path: Path, pattern: str) -> Path | None:
    if not path.exists():
        return None
    files = sorted(path.glob(pattern))
    return files[-1] if files else None


def main() -> None:
    parser = argparse.ArgumentParser(description="tsfresh OOS 月累积编排")
    parser.add_argument("--months", type=int, default=18,
                        help="as-of 快照窗口月数（默认 18，有界累积）")
    parser.add_argument("--skip-snapshots", action="store_true",
                        help="跳过快照/IC 重算（复用已有 tsfresh_ic_asof_*.json）")
    parser.add_argument("--skip-oos", action="store_true",
                        help="跳过逐因子 OOS 重算")
    parser.add_argument("--log-file", type=Path, default=None,
                        help="步骤输出同时写入该文件（后台运行时用）")
    args = parser.parse_args()

    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if args.log_file:
        args.log_file.parent.mkdir(parents=True, exist_ok=True)
        _fh = args.log_file.open("a", encoding="utf-8")
        handlers.append(logging.StreamHandler(_fh))
        global _LOG_HANDLE
        _LOG_HANDLE = _fh
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s",
                        datefmt="%H:%M:%S", handlers=handlers)
    t_start = time.time()

    # 前瞻可用性预检（无未来函数守卫：月末 T 需 NAV 覆盖 T+20 交易日）
    try:
        from scripts.tsfresh_asof_snapshots import (
            build_resolved_nav_wide,
            monthly_dates_with_forward,
        )
        from core.factor_utils import load_source_identified_nav_data
        _nav = load_source_identified_nav_data(252)
        _wide = build_resolved_nav_wide(_nav)
        _usable = monthly_dates_with_forward(_wide, 252, 20, args.months)
        log.info("NAV 池最后日期: %s；本月可计入月末截面: %s（%d 个）",
                 _wide.index[-1].date(), _usable[-1].date() if _usable else "-", len(_usable))
    except Exception as exc:  # pragma: no cover
        log.warning("前瞻预检跳过: %s", exc)

    before_ic = _latest(IC_DIR, "tsfresh_ic_asof_*.json")
    before_oos = _latest(OOS_DIR, "factor_oos_ic_*.json")
    snapshots_before = sorted(SNAPSHOT_DIR.glob("tsfresh_features_*.csv")) if SNAPSHOT_DIR.exists() else []

    if not args.skip_snapshots:
        _run("步骤1/3 增量 as-of 快照 + 无前视 IC",
             ["scripts/tsfresh_asof_snapshots.py", "--months", str(args.months), "--reuse-snapshots"])

    if not args.skip_oos:
        _run("步骤2/3 逐因子 Walk-Forward OOS IC",
             ["scripts/factor_oos_ic.py"])

    _run("步骤3/3 刷新因子注册表", ["scripts/_register_factors.py"])

    # 汇总
    after_ic = _latest(IC_DIR, "tsfresh_ic_asof_*.json")
    after_oos = _latest(OOS_DIR, "factor_oos_ic_*.json")
    snapshots_after = sorted(SNAPSHOT_DIR.glob("tsfresh_features_*.csv")) if SNAPSHOT_DIR.exists() else []
    new_snapshots = [p for p in snapshots_after if p not in snapshots_before]

    print(f"\n{'='*80}")
    print("  tsfresh OOS 累积结果")
    print(f"{'='*80}")
    if len(new_snapshots) <= 5:
        detail = ", ".join(p.name for p in new_snapshots) if new_snapshots else "无"
    else:
        detail = f"{len(new_snapshots)} 个 ({new_snapshots[0].name} ~ {new_snapshots[-1].name})"
    print(f"  快照: {len(snapshots_before)} -> {len(snapshots_after)} (新增 {detail})")
    if before_ic != after_ic or args.skip_snapshots:
        ic_data = json.loads(after_ic.read_text("utf-8")) if after_ic else {}
        print(f"  tsfresh IC: {after_ic.name if after_ic else '-'} "
              f"({ic_data.get('n_features', '?')} 特征, {ic_data.get('n_months', '?')} 月截面)")
    if before_oos != after_oos or args.skip_oos:
        oos_data = json.loads(after_oos.read_text("utf-8")) if after_oos else {}
        results = oos_data.get("results", {})
        tsf_oos = {k: v for k, v in results.items() if v.get("source") == "tsfresh"}
        from collections import Counter
        months_hist = Counter(int(v.get("oos_n_periods", 0)) for v in tsf_oos.values())
        print(f"  OOS IC: {after_oos.name if after_oos else '-'} "
              f"({len(results)} 因子, tsfresh {len(tsf_oos)}, OOS 月分布 {dict(sorted(months_hist.items()))})")
    reg = json.loads(REGISTRY_FILE.read_text("utf-8")) if REGISTRY_FILE.exists() else {}
    factors = reg.get("factors", {})
    tsf_reg = {k: v for k, v in factors.items() if v.get("source") == "tsfresh"}
    cand = sum(1 for v in tsf_reg.values() if v.get("oos_validation_status") == "candidate")
    print(f"  注册表: {reg.get('count', len(factors))} 因子 (tsfresh {len(tsf_reg)}, candidate {cand})")
    print(f"  总耗时: {((time.time() - t_start) / 60):.1f} 分钟")


if __name__ == "__main__":
    main()
