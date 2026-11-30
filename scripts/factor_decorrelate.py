"""因子去相关模块：对注册表因子做相关性分析，标注独立因子。

用贪心法选出低相关因子子集，标注哪些因子被保留/剔除。
去相关后的因子集适合做组合（GP/加权），避免重复信号。

用法：
    python scripts/factor_decorrelate.py
    python scripts/factor_decorrelate.py --threshold 0.7 --top 30
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

import numpy as np
import pandas as pd
from core.config import DATA_DIR
from core.factor_utils import NAV_DIR, compute_nav_factors

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

OUT_DIR = DATA_DIR / "factor"


# ── 数据加载 ──────────────────────────────────────────────────────────────────

def load_tsfresh_matrix() -> pd.DataFrame:
    """加载tsfresh特征矩阵（优先最新按月 as-of 快照，无前视）。

    旧 tsfresh_features.csv 是全历史静态截面，特征本身含未来信息，
    只用于相关性结构时也不应再作为首选；as-of 快照按滚动窗口逐月
    生成，截至截面日的数据计算，与 tsfresh IC 同源。
    """
    asof_dir = DATA_DIR / "factor" / "tsfresh" / "asof"
    asof_files = sorted(asof_dir.glob("tsfresh_features_*.csv"), reverse=True)
    feat_file = asof_files[0] if asof_files else DATA_DIR / "factor" / "tsfresh" / "tsfresh_features.csv"
    if not feat_file.exists():
        return pd.DataFrame()
    log.info("tsfresh 特征矩阵来源: %s", feat_file.name)
    df = pd.read_csv(feat_file, index_col=0)
    df.index = df.index.astype(str).str.zfill(6)
    return df


def load_nav_factor_matrix(min_nav: int = 252) -> pd.DataFrame:
    """计算NAV因子矩阵（逐基金）。"""
    frames: dict[str, pd.Series] = {}
    for f in NAV_DIR.glob("*.csv"):
        code = f.stem
        try:
            df = pd.read_csv(f, parse_dates=["date"]).sort_values("date")
            if len(df) >= min_nav:
                frames[code] = df.set_index("date")["nav"]
        except Exception:
            continue

    if not frames:
        return pd.DataFrame()

    nav_wide = pd.DataFrame(frames).sort_index().ffill()
    factor_dict: dict[str, dict[str, float]] = {}
    for i, code in enumerate(nav_wide.columns):
        nav_arr = nav_wide[code].dropna().values.astype(float)
        factors = compute_nav_factors(nav_arr, min_nav=min_nav)
        if factors:
            factor_dict[code] = factors
        if (i + 1) % 500 == 0:
            log.info("  NAV因子进度: %d/%d", i + 1, len(nav_wide.columns))

    return pd.DataFrame(factor_dict).T


def load_registered_factors() -> dict[str, dict]:
    """加载注册表。"""
    reg_file = DATA_DIR / "factor" / "registered_factors.json"
    if not reg_file.exists():
        return {}
    data = json.loads(reg_file.read_text(encoding="utf-8"))
    return data.get("factors", {})


# ── 相关性计算 ────────────────────────────────────────────────────────────────

def compute_correlation_matrix(factor_matrix: pd.DataFrame) -> pd.DataFrame:
    """计算因子间Pearson相关系数矩阵。"""
    # 去除NaN列
    clean = factor_matrix.dropna(axis=1, how="all")
    # 填充NaN为列均值
    clean = clean.fillna(clean.mean())
    return clean.corr(method="pearson")


# ── 贪心去相关 ────────────────────────────────────────────────────────────────

def greedy_decorrelate(
    corr_matrix: pd.DataFrame,
    ic_scores: dict[str, float],
    threshold: float = 0.7,
    max_factors: int = 0,
) -> tuple[list[str], list[str]]:
    """贪心法选择低相关因子。

    Args:
        corr_matrix: 因子相关系数矩阵。
        ic_scores: {factor_name: abs_ic} 用于排序。
        threshold: 相关性阈值（>threshold则剔除）。
        max_factors: 最多保留因子数（0=不限）。

    Returns:
        (selected, removed) — 保留和剔除的因子名列表。
    """
    # 按|IC|降序排列
    all_factors = list(corr_matrix.columns)
    ranked = sorted(all_factors, key=lambda f: ic_scores.get(f, 0), reverse=True)

    selected: list[str] = []
    removed: list[str] = []

    for factor in ranked:
        if max_factors and len(selected) >= max_factors:
            removed.append(factor)
            continue

        if not selected:
            selected.append(factor)
            continue

        # 检查与已选因子的最大相关性
        max_corr = 0.0
        for sel in selected:
            if sel in corr_matrix.index and factor in corr_matrix.columns:
                corr_val = abs(corr_matrix.loc[sel, factor])
                max_corr = max(max_corr, corr_val)

        if max_corr < threshold:
            selected.append(factor)
        else:
            removed.append(factor)

    return selected, removed


# ── 主函数 ────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="因子去相关")
    parser.add_argument("--threshold", type=float, default=0.7, help="相关性阈值")
    parser.add_argument("--top", type=int, default=30, help="最多保留因子数")
    parser.add_argument("--min-nav", type=int, default=252, help="最少NAV天数")
    args = parser.parse_args()

    log.info("=" * 60)
    log.info("因子去相关 (threshold=%.2f, top=%d)", args.threshold, args.top)
    log.info("=" * 60)

    # 1. 加载注册表
    log.info("加载注册表...")
    registry = load_registered_factors()
    if not registry:
        log.error("注册表为空")
        sys.exit(1)

    # 2. 按来源分组
    by_source: dict[str, list[str]] = {}
    for name, info in registry.items():
        src = info.get("source", "unknown")
        by_source.setdefault(src, []).append(name)

    for src, names in by_source.items():
        log.info("  %s: %d因子", src, len(names))

    # 3. 加载因子值矩阵
    log.info("加载因子值矩阵...")
    frames: list[pd.DataFrame] = []

    # tsfresh
    tsfresh = load_tsfresh_matrix()
    if not tsfresh.empty:
        # 只取注册的tsfresh因子
        tsfresh_names = by_source.get("tsfresh", [])
        tsfresh_cols = [n.replace("tsf_", "") for n in tsfresh_names if n.replace("tsf_", "") in tsfresh.columns]
        if tsfresh_cols:
            tsfresh_subset = tsfresh[tsfresh_cols]
            # 保持与注册表一致的原始特征名（不再加 tsf_ 前缀），
            # 否则 IC/来源查找和 factor_walkforward 消费端全部失配。
            frames.append(tsfresh_subset)
            log.info("  tsfresh: %d因子", len(tsfresh_cols))

    # NAV因子
    nav_names = by_source.get("nav", [])
    if nav_names:
        log.info("计算NAV因子...")
        nav_matrix = load_nav_factor_matrix(args.min_nav)
        if not nav_matrix.empty:
            nav_cols = [n for n in nav_names if n in nav_matrix.columns]
            if nav_cols:
                frames.append(nav_matrix[nav_cols])
                log.info("  nav: %d因子", len(nav_cols))

    if not frames:
        log.error("无因子数据")
        sys.exit(1)

    # 合并
    combined = pd.concat(frames, axis=1, join="inner")
    combined = combined.dropna(axis=1, how="all")
    log.info("合并因子矩阵: %d 基金 × %d 因子", *combined.shape)

    # 4. 计算相关性矩阵
    log.info("计算相关性矩阵...")
    corr_matrix = compute_correlation_matrix(combined)
    log.info("  %d × %d 相关系数矩阵", *corr_matrix.shape)

    # 5. 计算IC分数
    ic_scores: dict[str, float] = {}
    for name, info in registry.items():
        ic_val = abs(info.get("mean_ic", 0))
        ic_scores[name] = ic_val

    # 6. 贪心去相关
    log.info("贪心去相关...")
    selected, removed = greedy_decorrelate(
        corr_matrix, ic_scores,
        threshold=args.threshold,
        max_factors=args.top,
    )
    log.info("  保留: %d 因子", len(selected))
    log.info("  剔除: %d 因子", len(removed))

    # 7. 生成标注结果
    result: dict[str, dict] = {}
    for name in selected:
        info = registry.get(name, {})
        result[name] = {
            **info,
            "decorr_status": "selected",
            "decorr_reason": "低相关，保留",
        }

    for name in removed:
        info = registry.get(name, {})
        # 找到与哪个已选因子最相关
        max_corr_factor = ""
        max_corr_val = 0.0
        for sel in selected:
            if sel in corr_matrix.index and name in corr_matrix.columns:
                corr_val = abs(corr_matrix.loc[sel, name])
                if corr_val > max_corr_val:
                    max_corr_val = corr_val
                    max_corr_factor = sel

        result[name] = {
            **info,
            "decorr_status": "removed",
            "decorr_reason": f"与{max_corr_factor}相关{max_corr_val:.2f}",
            "corr_with": max_corr_factor,
            "corr_value": round(max_corr_val, 4),
        }

    # 8. 保存
    out_file = OUT_DIR / "registered_factors_decorrelated.json"
    out_data = {
        "decorrelated_at": pd.Timestamp.now().isoformat(),
        "threshold": args.threshold,
        "max_factors": args.top,
        "n_total": len(result),
        "n_selected": len(selected),
        "n_removed": len(removed),
        "selected_factors": selected,
        "factors": result,
    }
    out_file.write_text(
        json.dumps(out_data, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    log.info("保存: %s", out_file)

    # 9. 打印结果
    log.info("\n%s", "=" * 80)
    log.info("  去相关结果")
    log.info("%s", "=" * 80)

    log.info("\n保留因子 (%d个):", len(selected))
    for i, name in enumerate(selected, 1):
        info = registry.get(name, {})
        ic = info.get("mean_ic", 0)
        src = info.get("source", "?")
        log.info("  %2d. %-40s IC=%+.4f (%s)", i, name[:40], ic, src)

    log.info("\n剔除因子 (%d个):", len(removed))
    for name in removed[:20]:  # 只显示前20个
        info = result.get(name, {})
        reason = info.get("decorr_reason", "")
        ic = info.get("mean_ic", 0)
        log.info("  %-40s IC=%+.4f %s", name[:40], ic, reason)
    if len(removed) > 20:
        log.info("  ... +%d more", len(removed) - 20)

    # 10. 相关性热力图（top 10）
    if len(selected) >= 2:
        log.info("\n保留因子间相关性 (top 10):")
        sel_corr = corr_matrix.loc[selected[:10], selected[:10]]
        for i, f1 in enumerate(selected[:10]):
            for f2 in selected[:10]:
                if f1 != f2:
                    corr_val = sel_corr.loc[f1, f2]
                    if abs(corr_val) > 0.3:
                        log.info("  %s ↔ %s: %.2f", f1[:20], f2[:20], corr_val)


if __name__ == "__main__":
    main()
