"""finta 技术指标因子提取：从指数OHLCV数据提取市场级TA因子。

用法：
    python scripts/finta_factors.py                    # 提取因子
    python scripts/finta_factors.py --ic-test          # 同时跑IC测试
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

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

from core.config import DATA_DIR
from core.factor_utils import NAV_DIR, load_universe

# ── 路径 ──────────────────────────────────────────────────────────────────────

INDEX_DIR = DATA_DIR / "raw" / "market" / "index"
OUT_CSV = DATA_DIR / "historical" / "factor" / "finta_factors.csv"


# ── finta指标计算 ─────────────────────────────────────────────────────────────

def compute_finta_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """对单个指数的OHLCV DataFrame计算finta技术指标。

    Args:
        df: columns=[date, open, close, high, low, volume], 已按日期排序。

    Returns:
        DataFrame(index=date, columns=[rsi_14, macd, macd_signal, ...])
    """
    from finta import TA

    # finta要求列名小写且包含 open/high/low/close/volume
    df = df.copy()
    df.columns = [c.lower() for c in df.columns]
    df = df.set_index("date").sort_index()

    result = pd.DataFrame(index=df.index)

    # 动量（无量纲，可直接跨指数平均）
    result["rsi_14"] = TA.RSI(df)
    macd = TA.MACD(df)
    result["macd"] = macd["MACD"]
    result["macd_signal"] = macd["SIGNAL"]
    result["stoch"] = TA.STOCH(df)
    result["cci"] = TA.CCI(df)
    result["roc"] = TA.ROC(df, 12)
    result["ao"] = TA.AO(df)

    # 趋势
    result["ema_12"] = TA.EMA(df, 12)
    result["ema_26"] = TA.EMA(df, 26)
    result["adx"] = TA.ADX(df)

    # 波动（bb_width是比率，可平均；atr标准化为相对于close的比率）
    bbands = TA.BBANDS(df)
    bb_upper = bbands["BB_UPPER"]
    bb_middle = bbands["BB_MIDDLE"]
    bb_lower = bbands["BB_LOWER"]
    result["bb_width"] = (bb_upper - bb_lower) / bb_middle
    result["atr_pct"] = TA.ATR(df) / df["close"]

    # 成交量（标准化为相对于均值的比率，避免跨指数量级差异）
    obv = TA.OBV(df)
    adl = TA.ADL(df)
    efi = TA.EFI(df)
    result["obv_pct"] = obv / obv.rolling(60).mean()
    result["adl_pct"] = adl / adl.rolling(60).mean()
    result["efi_pct"] = efi / efi.rolling(60).mean()

    return result


# ── 多指数聚合 ────────────────────────────────────────────────────────────────

def load_all_index_data() -> dict[str, pd.DataFrame]:
    """加载所有指数CSV为DataFrame。"""
    indices = {}
    for f in INDEX_DIR.glob("*.csv"):
        code = f.stem
        try:
            df = pd.read_csv(f, parse_dates=["date"])
            if len(df) > 60:  # 至少60天数据
                indices[code] = df
        except Exception as e:
            log.warning("  跳过 %s: %s", code, e)
    return indices


def build_finta_factors(indices: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """对所有指数计算finta指标，取均值作为市场级因子。"""
    all_frames = []

    for code, df in indices.items():
        log.info("  计算 %s (%d行)", code, len(df))
        try:
            indicators = compute_finta_indicators(df)
            indicators["source"] = code
            all_frames.append(indicators)
        except Exception as e:
            log.warning("  %s 计算失败: %s", code, e)

    if not all_frames:
        return pd.DataFrame()

    # 每个日期取所有指数的均值（市场级聚合）
    combined = pd.concat(all_frames)
    # 对数值列取均值
    numeric_cols = [c for c in combined.columns if c != "source"]
    result = combined[numeric_cols].groupby(combined.index).mean()
    result.index.name = "date"
    return result


# ── IC测试 ────────────────────────────────────────────────────────────────────

def run_ic_test(factors: pd.DataFrame, forward_days: int = 20, method: str = "spearman") -> None:
    """对finta因子跑时间序列IC测试（市场级因子，所有基金同值）。

    Args:
        factors: 因子DataFrame（index=date, columns=因子名）。
        forward_days: 前瞻天数。
        method: IC方法名（spearman/kendall/pearson/ols/mi）。
    """
    from core.ic_engine import compute_ts_ic

    universe = load_universe()
    if not universe:
        log.error("基金池为空")
        return

    nav_frames: dict[str, pd.Series] = {}
    for code in universe:
        f = NAV_DIR / f"{code}.csv"
        if not f.exists():
            continue
        try:
            df = pd.read_csv(f, parse_dates=["date"]).sort_values("date")
            if len(df) > 252:
                nav_frames[code] = df.set_index("date")["nav"]
        except Exception:
            continue

    nav_wide = pd.DataFrame(nav_frames).sort_index().ffill()
    if nav_wide.empty:
        log.error("NAV数据为空")
        return

    log.info("共同日期: %d", len(set(factors.index) & set(nav_wide.index)))

    results: list[dict[str, object]] = []
    factor_cols = [c for c in factors.columns if c != "source"]

    for col in factor_cols:
        result = compute_ts_ic(factors[col], nav_wide, forward_days, method)
        if result is not None:
            results.append({"factor": col, **result})

    if results:
        df = pd.DataFrame(results).sort_values("mean_ic", key=abs, ascending=False)
        log.info("\n%s", "=" * 60)
        log.info("finta因子IC测试结果 (forward=%dd, method=%s)", forward_days, method)
        log.info("%s", "=" * 60)
        for _, row in df.iterrows():
            sig = "***" if abs(row["mean_ic"]) > 0.05 else "**" if abs(row["mean_ic"]) > 0.03 else ""
            log.info("  %-20s IC=%+.4f  p=%.4f  n=%d %s",
                     row["factor"], row["mean_ic"], row["p_value"], row["n_periods"], sig)
        log.info("\n有效因子 (|IC|>0.03): %d / %d",
                 (df["mean_ic"].abs() > 0.03).sum(), len(df))


# ── main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="finta技术指标因子提取")
    parser.add_argument("--ic-test", action="store_true", help="同时跑IC测试")
    parser.add_argument("--forward", type=int, default=20, help="前瞻天数")
    args = parser.parse_args()

    log.info("加载指数数据...")
    indices = load_all_index_data()
    if not indices:
        log.error("无指数数据")
        sys.exit(1)
    log.info("加载 %d 个指数", len(indices))

    log.info("计算finta指标...")
    factors = build_finta_factors(indices)
    if factors.empty:
        log.error("因子计算失败")
        sys.exit(1)

    # 保存
    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    factors.to_csv(OUT_CSV, encoding="utf-8-sig")
    log.info("保存 → %s (%d行, %d列)", OUT_CSV, len(factors), len(factors.columns))

    # 统计
    log.info("\n%s", "=" * 50)
    log.info("因子统计")
    for col in factors.columns:
        s = factors[col].dropna()
        if len(s) > 0:
            log.info("  %-20s mean=%+.4f  std=%.4f  [%.4f, %.4f]",
                     col, s.mean(), s.std(), s.min(), s.max())

    if args.ic_test:
        log.info("\n运行IC测试...")
        run_ic_test(factors, args.forward)


if __name__ == "__main__":
    main()
