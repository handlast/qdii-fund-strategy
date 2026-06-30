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

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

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

    Returns:
        (df_long, code_to_pool) — df_long有columns=[id, time, value]。
    """
    universe = load_universe()
    if not universe:
        log.error("基金池为空")
        return pd.DataFrame(), {}

    frames: list[pd.DataFrame] = []
    code_pool: dict[str, str] = {}
    skipped = 0

    for code, pool in universe.items():
        f = NAV_DIR / f"{code}.csv"
        if not f.exists():
            skipped += 1
            continue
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
        code_pool[code] = pool

    if skipped > 0:
        log.info("  跳过 %d 只基金（数据不足或缺失）", skipped)

    if not frames:
        return pd.DataFrame(), {}

    long_df = pd.concat(frames, ignore_index=True)
    log.info("  长格式: %d 行, %d 基金", len(long_df), len(code_pool))
    return long_df, code_pool


def load_nav_wide(min_nav: int = 252) -> pd.DataFrame:
    """加载NAV宽表: index=date, columns=code。"""
    universe = load_universe()
    frames: dict[str, pd.Series] = {}
    for code in universe:
        f = NAV_DIR / f"{code}.csv"
        if not f.exists():
            continue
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
    """对提取的特征跑截面IC测试。

    Returns:
        {feature_name: {mean_ic, icir, positive_pct, n_months}}。
    """
    monthly = nav_wide.index.to_period("M").unique()
    month_ends: list[pd.Timestamp] = []
    for period in monthly:
        mask = nav_wide.index.to_period("M") == period
        if mask.any():
            month_ends.append(nav_wide.index[mask][-1])

    result: dict[str, dict[str, float]] = {}
    feature_cols = list(features.columns)

    for col in feature_cols:
        ics: list[float] = []
        for dt in month_ends:
            dt_idx = nav_wide.index.get_loc(dt)
            if dt_idx + forward_days >= len(nav_wide):
                continue
            fwd = nav_wide.iloc[dt_idx + forward_days]
            cur = nav_wide.iloc[dt_idx]

            # 收集有因子值且有收益的基金
            vals: list[float] = []
            rets: list[float] = []
            for code in features.index:
                if code not in nav_wide.columns:
                    continue
                fv = features.loc[code, col]
                if pd.isna(fv):
                    continue
                if pd.isna(fwd.get(code)) or pd.isna(cur.get(code)) or cur[code] <= 0:
                    continue
                vals.append(float(fv))
                rets.append(float(fwd[code] / cur[code] - 1))

            if len(vals) < min_funds:
                continue
            ic, _ = spearmanr(vals, rets)
            if not np.isnan(ic):
                ics.append(ic)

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

    # 2. tsfresh特征提取
    log.info("提取tsfresh特征...")
    features = extract_features(long_df, chunk_size=args.chunk_size)
    if features.empty:
        log.error("特征提取失败")
        sys.exit(1)

    # 3. 加载NAV宽表（用于IC测试）
    log.info("加载NAV宽表...")
    nav_wide = load_nav_wide(args.min_nav)
    if nav_wide.empty:
        log.error("无NAV数据")
        sys.exit(1)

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
