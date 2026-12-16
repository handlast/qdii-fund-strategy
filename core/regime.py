"""牛熊市检测模块：基于基准指数3月动量+3月回撤双信号划分 bull/bear/neutral。

双信号规则（独立触发器，非加权）：
    bear: 3月最大回撤 < -10%（回撤触发）
    bull: 3月动量 > 15%（动量触发）
    neutral: 两者都不满足

阈值来源：
    2026-07-01 遗传算法多窗口对比（5/10/15/20年，DEAP框架，500个体×50代）。
    GA搜索18个特征（动量/波动率/VIX/利率/信用利差/黄金/美元指数等）的最优权重+阈值，
    结果显示仅 mom_3m 和 max_dd_3m 在所有4个时间窗口的Top 3特征中稳定出现（4/4）。
    其他特征（YieldSpreadUS_chg、VIX_chg等）仅在部分窗口有效，不具稳健性。

    GA优化的阈值范围：bear -7%~-10%, bull 对应加权阈值。
    本模块取保守值：bear=-10%, bull=15%（原始尺度）。

权威性说明：
    - 无学术论文直接支持这组阈值，属于数据驱动的经验参数
    - 10%回撤与传统"修正(correction)"定义一致（Investopedia: 10%+ decline）
    - 15%季度动量对应年化~70%涨幅，属于强势行情
    - 阈值可通过 force_recompute=True 重新标定
    - GA结果保存在 data/factor/regime_evolved/ 目录

用法：
    from core.regime import load_regimes, get_regime, get_regime_mask

    regimes = load_regimes()
    r = get_regime(regimes, pd.Timestamp("2025-06-30"))
    mask = get_regime_mask(regimes, dates_list, "bull")
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
import tempfile

import numpy as np
import pandas as pd

from core.config import DATA_DIR

log = logging.getLogger(__name__)

REGIME_CACHE = DATA_DIR / "regimes.csv"
BENCHMARK = "sh000300"  # 沪深300

# ── 阈值常量 ──────────────────────────────────────────────────────────────────
# 来源：scripts/regime_evolve.py GA多窗口对比（2026-07-01）
# 500个体 × 50代 × 4窗口(5/10/15/20年)
# 稳健特征：mom_3m(4/4), max_dd_3m(4/4)
# GA阈值范围：bear -7%~-10%, 本模块取保守值-10%
BEAR_MAX_DD_THRESHOLD: float = -10.0  # 3月最大回撤阈值(%)
BULL_MOM_THRESHOLD: float = 15.0      # 3月动量阈值(%)


def _calc_max_dd_3m(monthly_close: pd.Series) -> pd.Series:
    """计算滚动3月最大回撤(%)。

    对每个月末，回看3个月的收盘价序列，计算从高点的最大回撤。

    Args:
        monthly_close: 月末收盘价序列。

    Returns:
        月末最大回撤序列(负值，如-12.5表示回撤12.5%)。
    """
    result = pd.Series(np.nan, index=monthly_close.index)
    values = monthly_close.values
    for i in range(3, len(values)):
        chunk = values[i - 3:i + 1]  # 四个采样点，覆盖三个月间隔
        if not np.isfinite(chunk[-1]) or chunk[-1] <= 0:
            continue
        valid_values = chunk[np.isfinite(chunk) & (chunk > 0)]
        if len(valid_values) >= 2:
            peaks = np.maximum.accumulate(valid_values)
            result.iloc[i] = np.min((valid_values / peaks - 1) * 100)
    return result


def load_regimes(force_recompute: bool = False) -> pd.DataFrame:
    """加载或计算牛熊市划分。

    使用双信号规则：
        bear: max_dd_3m < -10%（3月回撤触发）
        bull: mom_3m > 15%（3月动量触发）
        neutral: 两者都不满足

    Returns:
        DataFrame(date, close, mom_3m, max_dd_3m, regime)
        regime: "bull" / "bear" / "neutral" / "unknown"
    """
    if REGIME_CACHE.exists() and not force_recompute:
        df = pd.read_csv(REGIME_CACHE, parse_dates=["date"])
        # 兼容旧格式（无max_dd_3m列时重新计算）
        if "max_dd_3m" not in df.columns:
            log.info("缓存缺少max_dd_3m列，重新计算")
            return load_regimes(force_recompute=True)
        log.info("加载regime缓存: %d行", len(df))
        return df

    log.info("从基准指数计算regime（双信号: mom_3m + max_dd_3m）...")
    idx_path = DATA_DIR / "raw" / "market" / "index" / f"{BENCHMARK}.csv"
    if not idx_path.exists():
        log.error("基准指数文件不存在: %s", idx_path)
        return pd.DataFrame(columns=["date", "close", "mom_3m", "max_dd_3m", "regime"])

    bench = pd.read_csv(idx_path, parse_dates=["date"]).sort_values("date")
    bench["close"] = bench["close"].astype(float)

    # 每个月保留真实最后一个观测日，不能把尚未结束的当月标成未来日历月末。
    bench = bench.dropna(subset=["date"]).drop_duplicates("date", keep="last")
    monthly = (
        bench.groupby(bench["date"].dt.to_period("M"), sort=True)
        .tail(1)
        .sort_values("date")
        .set_index("date")
    )
    monthly = monthly.dropna(subset=["close"])
    monthly["close"] = monthly["close"].astype(float)

    # 3个月动量
    monthly["mom_3m"] = monthly["close"].pct_change(3) * 100

    # 3个月最大回撤
    monthly["max_dd_3m"] = _calc_max_dd_3m(monthly["close"])

    # 双信号分类（独立触发器，非加权）
    def classify(row: pd.Series) -> str:
        mom = row["mom_3m"]
        dd = row["max_dd_3m"]
        if pd.isna(mom) or pd.isna(dd):
            return "unknown"
        if dd < BEAR_MAX_DD_THRESHOLD:  # 回撤触发：-10%
            return "bear"
        if mom > BULL_MOM_THRESHOLD:    # 动量触发：+15%
            return "bull"
        return "neutral"

    monthly["regime"] = monthly.apply(classify, axis=1)

    result = monthly.reset_index()[["date", "close", "mom_3m", "max_dd_3m", "regime"]]
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8-sig",
            newline="",
            dir=REGIME_CACHE.parent,
            prefix=".regimes.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary = Path(handle.name)
            result.to_csv(handle, index=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, REGIME_CACHE)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    log.info("保存regime: %d行", len(result))
    return result


def _normalize_regime_date(value: object) -> pd.Timestamp:
    """Normalize to a timezone-free calendar day for strict prior-day lookup."""
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is not None:
        timestamp = timestamp.tz_localize(None)
    return timestamp.normalize()


def get_regime(regimes: pd.DataFrame, dt: pd.Timestamp) -> str:
    """获取指定日期的regime。

    找到严格早于 dt 的最近一条已过去日历日记录。
    """
    if regimes.empty:
        return "unknown"
    query_date = _normalize_regime_date(dt)
    eligible = [
        (_normalize_regime_date(value), index)
        for index, value in regimes["date"].items()
        if _normalize_regime_date(value) < query_date
    ]
    if not eligible:
        return "unknown"
    _, idx = max(eligible, key=lambda item: item[0])
    return str(regimes.loc[idx, "regime"])


def get_regime_mask(
    regimes: pd.DataFrame,
    dates: list[pd.Timestamp],
    target_regime: str,
) -> list[bool]:
    """返回布尔掩码，标记dates中哪些属于target_regime。

    Args:
        regimes: load_regimes() 返回的 DataFrame。
        dates: 日期列表。
        target_regime: "bull" / "bear" / "neutral" / "all"

    Returns:
        与dates等长的bool列表。
    """
    if target_regime == "all":
        return [True] * len(dates)

    # 建立规范化日历日到 regime 的映射。
    regime_map: dict[pd.Timestamp, str] = {}
    for _, row in regimes.iterrows():
        regime_map[_normalize_regime_date(row["date"])] = row["regime"]

    # 对每个日期，只找严格早于该日的最近记录。
    sorted_keys = sorted(regime_map.keys())
    result: list[bool] = []
    for raw_dt in dates:
        dt = _normalize_regime_date(raw_dt)
        matched = "unknown"
        for rk in reversed(sorted_keys):
            if rk < dt:
                matched = regime_map[rk]
                break
        result.append(matched == target_regime)
    return result


def validate_regimes(regimes: pd.DataFrame) -> bool:
    """校验regime数据质量。"""
    if regimes.empty:
        log.error("regime数据为空")
        return False

    n = len(regimes)
    counts = regimes["regime"].value_counts()
    bull = counts.get("bull", 0)
    bear = counts.get("bear", 0)
    neutral = counts.get("neutral", 0)
    unknown = counts.get("unknown", 0)

    log.info("Regime分布: bull=%d, bear=%d, neutral=%d, unknown=%d", bull, bear, neutral, unknown)

    # 检查: 不能全是一种
    if bull == n or bear == n or neutral == n or unknown == n:
        log.error("regime单一，无效")
        return False

    # 检查: unknown占比不能太高
    if unknown > n * 0.3:
        log.warning("unknown占比过高: %d/%d", unknown, n)

    # 检查: 牛熊切换合理性（不能频繁切换）
    transitions = (regimes["regime"] != regimes["regime"].shift(1)).sum()
    log.info("regime切换次数: %d (平均每段%.1f月)", transitions, n / max(transitions, 1))

    # 检查: 熊市期间确实有回撤
    if "max_dd_3m" in regimes.columns:
        bear_rows = regimes[regimes["regime"] == "bear"]
        if not bear_rows.empty:
            avg_bear_dd = bear_rows["max_dd_3m"].mean()
            log.info("熊市平均3月回撤: %.2f%% (阈值%.1f%%)", avg_bear_dd, BEAR_MAX_DD_THRESHOLD)
            if avg_bear_dd > BEAR_MAX_DD_THRESHOLD:
                log.warning("熊市平均回撤未达阈值，分类可能有误")

    return True


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    regimes = load_regimes(force_recompute=True)
    validate_regimes(regimes)

    # 打印最近regime
    print(f"\n阈值: bear={BEAR_MAX_DD_THRESHOLD}% (回撤), bull={BULL_MOM_THRESHOLD}% (动量)")
    print("来源: GA多窗口对比 (500个体×50代×4窗口, 2026-07-01)\n")
    print("最近12个月:")
    for _, row in regimes.tail(12).iterrows():
        dd = row.get("max_dd_3m", float("nan"))
        print(f"  {row['date'].strftime('%Y-%m')}  {row['regime']:<8s}  mom={row['mom_3m']:+.2f}%  dd={dd:+.2f}%")
