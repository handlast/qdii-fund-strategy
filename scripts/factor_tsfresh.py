"""tsfresh 自动因子挖掘：从NAV日收益率序列自动提取时间序列特征。

用tsfresh EfficientFCParameters（73个特征函数）对每只基金的NAV日收益率
序列做自动特征提取，替代手写规则因子。提取后跑截面IC测试筛选有效因子。

用法：
    python scripts/factor_tsfresh.py
    python scripts/factor_tsfresh.py --min-nav 252 --forward 20 --top 20
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

import numpy as np
import pandas as pd
from core.ic_engine import compute_ic
from core.config import DATA_DIR
from core.factor_utils import NAV_DIR, load_universe

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

# ── 输出路径 ──────────────────────────────────────────────────────────────────

OUT_DIR = DATA_DIR / "factor" / "tsfresh"
IC_OUT_DIR = DATA_DIR / "factor" / "ic"


# ── 数据准备 ──────────────────────────────────────────────────────────────────

def load_nav_long(min_nav: int = 252) -> tuple[pd.DataFrame, dict[str, str]]:
    """加载NAV数据为tsfresh长格式: (id, time, value)。

    扫描NAV目录全部文件，不依赖 funds_universe.csv。

    Returns:
        (df_long, code_to_pool) — df_long有columns=[id, time, value]。
    """
    frames: list[pd.DataFrame] = []
    code_pool: dict[str, str] = {}
    skipped = 0

    for f in sorted(NAV_DIR.glob("*.csv")):
        code = f.stem
        try:
            df = pd.read_csv(f, parse_dates=["date"]).sort_values("date")
        except Exception as e:
            log.debug("skip %s: %s", code, e)
            skipped += 1
            continue
        if len(df) < min_nav:
            skipped += 1
            continue

        # 用daily_return_pct作为tsfresh输入（平稳序列）
        rets = df["daily_return_pct"].values.astype(float)
        dates = df["date"].values

        chunk = pd.DataFrame({
            "id": code,
            "time": np.arange(len(rets)),
            "value": rets,
        })
        frames.append(chunk)
        code_pool[code] = "all"

    if skipped > 0:
        log.info("  跳过 %d 只基金（数据不足或缺失）", skipped)

    if not frames:
        return pd.DataFrame(), {}

    long_df = pd.concat(frames, ignore_index=True)
    log.info("  长格式: %d 行, %d 基金", len(long_df), len(code_pool))
    return long_df, code_pool


def load_nav_wide(min_nav: int = 252) -> pd.DataFrame:
    """加载NAV宽表: index=date, columns=code。扫描NAV目录全部文件。"""
    frames: dict[str, pd.Series] = {}
    for f in NAV_DIR.glob("*.csv"):
        code = f.stem
        try:
            df = pd.read_csv(f, parse_dates=["date"]).sort_values("date")
        except Exception:
            continue
        if len(df) >= min_nav:
            frames[code] = df.set_index("date")["nav"]
    if not frames:
        return pd.DataFrame()
    return pd.DataFrame(frames).sort_index().ffill()


# ── tsfresh 特征提取 ──────────────────────────────────────────────────────────

def extract_features(
    long_df: pd.DataFrame,
    chunk_size: int = 50,
) -> pd.DataFrame:
    """用tsfresh提取特征，分块避免内存溢出。

    Returns:
        DataFrame(index=fund_code, columns=feature_names)。
    """
    from tsfresh import extract_features
    from tsfresh.feature_extraction import EfficientFCParameters

    settings = EfficientFCParameters()
    # 禁用慢速特征
    for slow_key in ["matrix_profile", "query_similarity_count"]:
        if slow_key in settings:
            del settings[slow_key]

    codes = long_df["id"].unique()
    all_chunks: list[pd.DataFrame] = []

    for i in range(0, len(codes), chunk_size):
        chunk_codes = codes[i:i + chunk_size]
        chunk_df = long_df[long_df["id"].isin(chunk_codes)]
        log.info("    chunk %d/%d: %d 基金",
                 i // chunk_size + 1,
                 (len(codes) + chunk_size - 1) // chunk_size,
                 len(chunk_codes))

        try:
            feat = extract_features(
                chunk_df,
                column_id="id",
                column_sort="time",
                default_fc_parameters=settings,
                disable_progressbar=True,
                n_jobs=1,  # Windows兼容
            )
            all_chunks.append(feat)
        except Exception as e:
            log.warning("    chunk %d 失败: %s", i // chunk_size + 1, e)

    if not all_chunks:
        return pd.DataFrame()

    result = pd.concat(all_chunks)
    # 去除全NaN列
    result = result.dropna(axis=1, how="all")
    # 去除常数列
    nunique = result.nunique()
    const_cols = nunique[nunique <= 1].index.tolist()
    if const_cols:
        result = result.drop(columns=const_cols)
        log.info("  去除 %d 个常数列", len(const_cols))

    log.info("  最终特征: %d 个", result.shape[1])
    return result


# ── IC 测试 ────────────────────────────────────────────────────────────────────

def compute_factor_ic(
    features: pd.DataFrame,
    nav_wide: pd.DataFrame,
    forward_days: int = 20,
    min_funds: int = 30,
) -> dict[str, dict[str, float]]:
    """对提取的特征跑截面IC测试（向量化版本）。

    Returns:
        {feature_name: {mean_ic, icir, positive_pct, n_months}}。
    """
    # 月度截面日期
    monthly = nav_wide.index.to_period("M").unique()
    month_ends: list[pd.Timestamp] = []
    for period in monthly:
        mask = nav_wide.index.to_period("M") == period
        if mask.any():
            month_ends.append(nav_wide.index[mask][-1])

    # 对齐：只保留features和nav_wide共有基金
    common_codes = features.index.intersection(nav_wide.columns)
    feat_aligned = features.loc[common_codes].values  # (n_funds, n_features)
    feature_cols = list(features.columns)
    n_features = len(feature_cols)

    # 预算每个月的前瞻收益向量
    monthly_data: list[tuple[np.ndarray, np.ndarray]] = []
    for dt in month_ends:
        if dt not in nav_wide.index:
            continue
        cur = nav_wide.loc[dt, common_codes].values.astype(float)
        future_dates = nav_wide.index[nav_wide.index > dt]
        if len(future_dates) < forward_days:
            continue
        fwd = nav_wide.loc[future_dates[forward_days - 1], common_codes].values.astype(float)

        # 有效mask：cur>0 且 fwd非NaN
        valid = (~np.isnan(cur)) & (~np.isnan(fwd)) & (cur > 0)
        if valid.sum() < min_funds:
            continue
        rets = np.where(valid, fwd / cur - 1, np.nan)
        monthly_data.append((valid, rets))

    # 批量计算IC：每个月一次性算所有特征 vs 收益的Spearman相关
    result: dict[str, dict[str, float]] = {}
    feature_ics: list[list[float]] = [[] for _ in range(n_features)]
    n_months = len(monthly_data)
    log.info("  IC计算: %d 特征 × %d 月", n_features, n_months)

    from scipy.stats import spearmanr as _spearmanr

    for mi, (valid, rets) in enumerate(monthly_data):
        valid_rets = rets[valid]
        feat_month = feat_aligned[valid]  # (n_valid, n_features)

        # 逐特征去掉NaN（不同特征的NaN位置可能不同）
        # 不用 any(axis=1)，改用逐列处理
        ret_clean_mask = ~np.isnan(valid_rets)

        for i in range(n_features):
            fv = feat_month[:, i]
            fv_mask = ~np.isnan(fv) & ret_clean_mask
            if fv_mask.sum() < min_funds:
                continue
            fv_clean = fv[fv_mask]
            ret_c = valid_rets[fv_mask]
            # spearmanr with 2 arrays returns (correlation, pvalue)
            ic, _ = _spearmanr(fv_clean, ret_c)
            if np.isfinite(ic):
                feature_ics[i].append(ic)

        if (mi + 1) % 20 == 0 or mi == n_months - 1:
            log.info("  IC进度: %d/%d 月", mi + 1, n_months)

    for i, col in enumerate(feature_cols):
        ics = feature_ics[i]
        if len(ics) >= 3:
            arr = np.array(ics)
            mean_ic = float(arr.mean())
            std_ic = float(arr.std()) if len(arr) > 1 else 1.0
            result[col] = {
                "mean_ic": round(mean_ic, 6),
                "icir": round(mean_ic / std_ic, 4) if std_ic > 1e-10 else 0.0,
                "positive_pct": round(float((arr > 0).mean()), 4),
                "n_months": len(ics),
            }

    return result


# ── 因子注册 ──────────────────────────────────────────────────────────────────

def build_factor_registry(
    features: pd.DataFrame,
    ic_results: dict[str, dict[str, float]],
    top_n: int = 20,
    min_ic: float = 0.0,
) -> dict[str, dict[str, object]]:
    """构建因子注册表，包含挖掘方法和计算方式。

    Args:
        top_n: 最多注册因子数（0=不限）。
        min_ic: 最低|IC|阈值（>0时按阈值筛选，忽略top_n）。

    Returns:
        {factor_id: {feature_name, mining_method, computation, direction,
                     mean_ic, icir, positive_pct, n_months, n_funds}}。
    """
    ranked = sorted(
        ic_results.items(),
        key=lambda x: abs(x[1]["mean_ic"]),
        reverse=True,
    )
    if min_ic > 0:
        ranked = [(k, v) for k, v in ranked if abs(v["mean_ic"]) >= min_ic]
    else:
        ranked = ranked[:top_n]

    registry: dict[str, dict[str, object]] = {}
    for feat_name, ic_info in ranked:
        factor_id = f"tsf_{feat_name}"
        direction = 1 if ic_info["mean_ic"] >= 0 else -1

        # 解析tsfresh特征名 → 人类可读描述
        parts = feat_name.split("__")
        if len(parts) >= 2:
            func_name = parts[0]
            param_str = "__".join(parts[1:])
        else:
            func_name = feat_name
            param_str = ""

        registry[factor_id] = {
            "feature_name": feat_name,
            "mining_method": "tsfresh EfficientFCParameters 自动提取",
            "computation": f"tsfresh.{func_name}(daily_return_pct"
                          + (f", {param_str}" if param_str else "")
                          + ")",
            "direction": direction,
            "mean_ic": ic_info["mean_ic"],
            "icir": ic_info["icir"],
            "positive_pct": ic_info["positive_pct"],
            "n_months": ic_info["n_months"],
            "n_funds": int(features.shape[0]),
            "source": "NAV日收益率序列",
        }

    return registry


# ── 保存 ──────────────────────────────────────────────────────────────────────

def save_registry(
    registry: dict[str, dict[str, object]],
    out_dir: Path,
) -> Path:
    """保存因子注册表JSON。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "tsfresh_registry.json"

    out_data = {
        "mined_at": pd.Timestamp.now().isoformat(),
        "mining_method": "tsfresh EfficientFCParameters",
        "n_factors": len(registry),
        "factors": registry,
    }
    out_file.write_text(
        json.dumps(out_data, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    return out_file


def save_ic_results(
    ic_results: dict[str, dict[str, float]],
    out_dir: Path,
) -> Path:
    """保存全部特征的IC结果（735个）。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "tsfresh_ic_all.json"

    ranked = sorted(ic_results.items(), key=lambda x: abs(x[1]["mean_ic"]), reverse=True)
    out_data = {
        "mined_at": pd.Timestamp.now().isoformat(),
        "n_features": len(ic_results),
        "results": dict(ranked),
    }
    out_file.write_text(
        json.dumps(out_data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return out_file


def save_features_csv(
    features: pd.DataFrame,
    registry: dict[str, dict[str, object]],
    out_dir: Path,
) -> Path:
    """保存全部提取的特征值CSV（735个），注册因子加tsf_前缀。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "tsfresh_features.csv"

    df = features.copy()
    # 注册的因子重命名为tsf_前缀
    rename = {v["feature_name"]: k for k, v in registry.items()
              if v["feature_name"] in features.columns}
    df = df.rename(columns=rename)
    df.index.name = "fund_code"
    df.to_csv(out_file)
    return out_file


# ── 主函数 ────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="tsfresh自动因子挖掘")
    parser.add_argument("--min-nav", type=int, default=252, help="最少NAV天数")
    parser.add_argument("--forward", type=int, default=20, help="前瞻天数")
    parser.add_argument("--min-funds", type=int, default=30, help="最少基金数")
    parser.add_argument("--top", type=int, default=20, help="保留top N因子")
    parser.add_argument("--min-ic", type=float, default=0.0, help="最低|IC|阈值（>0时按阈值筛选）")
    parser.add_argument("--chunk-size", type=int, default=50, help="分块大小")
    parser.add_argument("--force", action="store_true", help="强制重新提取特征")
    parser.add_argument("--allow-historical-ic", action="store_true",
                        help="显式允许历史IC（仅在已有按月as-of特征快照时使用）")
    args = parser.parse_args()

    if args.min_nav < 60:
        log.error("min_nav 必须 >= 60, got %d", args.min_nav)
        sys.exit(1)
    if args.forward < 1:
        log.error("forward 必须 >= 1, got %d", args.forward)
        sys.exit(1)

    t0 = time.time()
    log.info("tsfresh自动因子挖掘 (min_nav=%d, forward=%d, top=%d)",
             args.min_nav, args.forward, args.top)
    log.info("=" * 60)

    # 1. 加载NAV数据
    log.info("加载NAV数据...")
    long_df, code_pool = load_nav_long(args.min_nav)
    if long_df.empty:
        log.error("无数据")
        sys.exit(1)

    # 2. tsfresh特征提取（或加载已有）
    feat_cache = OUT_DIR / "tsfresh_features_raw.csv"
    if feat_cache.exists() and not args.force:
        log.info("加载已有特征: %s", feat_cache)
        features = pd.read_csv(feat_cache, index_col=0)
        # 统一基金代码格式：6位字符串
        features.index = features.index.astype(str).str.zfill(6)
        log.info("  %d 基金, %d 特征", features.shape[0], features.shape[1])
    else:
        log.info("提取tsfresh特征...")
        features = extract_features(long_df, chunk_size=args.chunk_size)
        if features.empty:
            log.error("特征提取失败")
            sys.exit(1)
        # 立刻保存，防止IC阶段出问题丢数据
        feat_cache.parent.mkdir(parents=True, exist_ok=True)
        features.to_csv(feat_cache)
        log.info("特征已缓存: %s", feat_cache)

    # 3. 加载NAV宽表（用于IC测试）
    log.info("加载NAV宽表...")
    nav_wide = load_nav_wide(args.min_nav)
    if nav_wide.empty:
        log.error("无NAV数据")
        sys.exit(1)

    if not args.allow_historical_ic:
        log.info("仅生成当前截面特征；跳过历史IC和因子注册（需要按月as-of快照）")
        features.to_csv(OUT_DIR / "tsfresh_features_current.csv")
        return

    # 4. IC测试
    log.info("计算因子IC (forward=%dd)...", args.forward)
    ic_results = compute_factor_ic(
        features, nav_wide,
        forward_days=args.forward,
        min_funds=args.min_funds,
    )
    if not ic_results:
        log.error("无有效IC结果")
        sys.exit(1)

    # 5. 因子注册
    if args.min_ic > 0:
        log.info("注册因子 (|IC| >= %.3f)...", args.min_ic)
    else:
        log.info("注册top %d因子...", args.top)
    registry = build_factor_registry(
        features, ic_results, top_n=args.top, min_ic=args.min_ic,
    )

    # 6. 保存
    log.info("保存结果...")
    reg_file = save_registry(registry, OUT_DIR)
    feat_file = save_features_csv(features, registry, OUT_DIR)
    ic_file = save_ic_results(ic_results, OUT_DIR)

    # 7. 打印结果
    log.info("\n%s", "=" * 80)
    log.info("  tsfresh 因子挖掘结果")
    log.info("%s", "=" * 80)
    log.info("  %-40s %8s %8s %6s %5s",
             "Factor ID", "IC", "ICIR", "正IC%", "月数")
    log.info("  %s", "-" * 75)

    for fid, info in sorted(
        registry.items(),
        key=lambda x: abs(x[1]["mean_ic"]),
        reverse=True,
    ):
        sig = "***" if abs(info["mean_ic"]) > 0.03 else \
              "**" if abs(info["mean_ic"]) > 0.02 else \
              "*" if abs(info["mean_ic"]) > 0.01 else ""
        log.info("  %-40s %+8.4f %+8.4f %5.0f%% %5d %s",
                 fid, info["mean_ic"], info["icir"],
                 info["positive_pct"] * 100, info["n_months"], sig)

    elapsed = time.time() - t0
    log.info("\n完成: %.1fs, %d 因子注册, %d 特征IC", elapsed, len(registry), len(ic_results))
    log.info("  注册表 → %s", reg_file)
    log.info("  特征值 → %s", feat_file)
    log.info("  全量IC → %s", ic_file)


if __name__ == "__main__":
    main()
