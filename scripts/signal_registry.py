"""T信号注册表：评估市场级择时信号的有效性。

市场级因子（heat/momentum/market/policy）不用于选基金，而是择时。
评估指标：
  - 命中率：信号发出后N天市场涨的概率
  - 牛熊准确率：信号识别牛熊的准确度
  - 信号收益：跟信号操作的累计收益 vs 买入持有
  - 提前量：信号提前多少天预警

用法：
    python scripts/signal_registry.py
    python scripts/signal_registry.py --forward 20 --threshold 0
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
from core.factor_utils import NAV_DIR

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

JSON_DIR = DATA_DIR / "factor" / "daily"
OUT_DIR = DATA_DIR / "factor" / "signals"


# ── 市场收益基准 ─────────────────────────────────────────────────────────────

def load_market_returns() -> pd.Series:
    """加载市场等权平均日收益（用所有基金NAV计算）。"""
    frames: dict[str, pd.Series] = {}
    for f in NAV_DIR.glob("*.csv"):
        try:
            df = pd.read_csv(f, parse_dates=["date"]).sort_values("date")
            if len(df) >= 252:
                frames[f.stem] = df.set_index("date")["nav"]
        except Exception:
            continue

    nav_wide = pd.DataFrame(frames).sort_index().ffill()
    # 等权平均日收益
    daily_ret = nav_wide.pct_change().mean(axis=1)
    return daily_ret.dropna()


def load_monthly_returns(market_ret: pd.Series) -> pd.Series:
    """月度市场收益。"""
    monthly = market_ret.resample("ME").apply(lambda x: (1 + x).prod() - 1)
    return monthly.dropna()


# ── 信号加载 ─────────────────────────────────────────────────────────────────

def load_signals() -> dict[str, pd.Series]:
    """加载所有市场级信号（heat/momentum/market/policy）。

    从 data/factor/daily/{date}.json 文件中提取。
    每个JSON有：顶层数值字段 + heat.* + momentum.* 嵌套字段。
    """
    if not JSON_DIR.exists():
        return {}

    # 收集所有日期的数据
    all_data: dict[str, dict[str, float]] = {}  # factor_name -> {date_str: value}

    for f in sorted(JSON_DIR.glob("*.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue

        date_str = data.get("date")
        if not date_str:
            continue

        # 顶层数值字段
        for key, val in data.items():
            if isinstance(val, (int, float)) and key != "date":
                all_data.setdefault(key, {})[date_str] = float(val)

        # heat.* 嵌套字段
        heat = data.get("heat", {})
        if isinstance(heat, dict):
            for key, val in heat.items():
                if isinstance(val, (int, float)) and key != "date":
                    all_data.setdefault(f"heat.{key}", {})[date_str] = float(val)

        # momentum.* 嵌套字段
        momentum = data.get("momentum", {})
        if isinstance(momentum, dict):
            for key, val in momentum.items():
                if isinstance(val, (int, float)) and key != "date":
                    all_data.setdefault(f"momentum.{key}", {})[date_str] = float(val)

        # policy.* 嵌套字段（跳过非数值的）
        policy = data.get("policy", {})
        if isinstance(policy, dict):
            for key, val in policy.items():
                if isinstance(val, (int, float)):
                    all_data.setdefault(f"policy.{key}", {})[date_str] = float(val)

    # 转为Series
    signals: dict[str, pd.Series] = {}
    for factor_name, date_vals in all_data.items():
        if len(date_vals) < 30:  # 至少30天数据
            continue
        series = pd.Series(date_vals, dtype=float)
        series.index = pd.to_datetime(series.index)
        signals[factor_name] = series.sort_index()

    return signals


# ── 信号评估 ─────────────────────────────────────────────────────────────────

def evaluate_signal(
    signal: pd.Series,
    market_ret: pd.Series,
    forward_days: int = 20,
    threshold: float = 0.0,
) -> dict:
    """评估单个信号的有效性（去趋势后）。

    信号先做一阶差分（变化量），再评估。
    """
    # 对齐日期
    common_dates = signal.index.intersection(market_ret.index)
    if len(common_dates) < 30:
        return {"error": "数据不足"}

    sig = signal.loc[common_dates].copy()

    # 去趋势：一阶差分（变化量而非绝对值）
    sig_diff = sig.diff().dropna()
    if sig_diff.std() < 1e-10:
        return {"error": "信号为常数"}
    # 标准化为z-score
    sig_z = (sig_diff - sig_diff.mean()) / sig_diff.std()

    # 计算前瞻收益
    fwd_returns: list[tuple[pd.Timestamp, float, float]] = []
    for dt in sig_z.index:
        if dt not in market_ret.index:
            continue
        future = market_ret.index[market_ret.index > dt]
        if len(future) < forward_days:
            continue
        fwd_dt = future[forward_days - 1]
        fwd_ret = market_ret.loc[dt:fwd_dt].sum()
        fwd_returns.append((dt, sig_z.loc[dt], fwd_ret))

    if len(fwd_returns) < 20:
        return {"error": "前瞻收益不足"}

    df = pd.DataFrame(fwd_returns, columns=["date", "signal", "fwd_ret"])
    df = df.dropna()

    # 1. 命中率：信号>threshold时，市场涨的概率
    bullish = df[df["signal"] > threshold]
    bearish = df[df["signal"] <= threshold]

    hit_rate_bull = (bullish["fwd_ret"] > 0).mean() if len(bullish) > 0 else 0
    hit_rate_bear = (bearish["fwd_ret"] <= 0).mean() if len(bearish) > 0 else 0

    # 方向一致性：信号方向与收益方向一致的比例
    direction_match = ((df["signal"] > 0) == (df["fwd_ret"] > 0)).mean()

    # 2. 信号IC（Spearman）
    signal_ic = df["signal"].corr(df["fwd_ret"], method="spearman")

    # 3. 牛熊识别
    bull_threshold = df["fwd_ret"].quantile(0.6)
    bear_threshold = df["fwd_ret"].quantile(0.4)
    actual_bull = df["fwd_ret"] > bull_threshold
    actual_bear = df["fwd_ret"] < bear_threshold
    pred_bull = df["signal"] > threshold

    bull_accuracy = (actual_bull & pred_bull).sum() / max(actual_bull.sum(), 1)
    bear_accuracy = (actual_bear & ~pred_bull).sum() / max(actual_bear.sum(), 1)

    # 4. 年化收益对比（信号择时 vs 买入持有）
    n_years = len(df) * forward_days / 252
    if n_years > 0:
        df["strategy_ret"] = np.where(df["signal"] > threshold, df["fwd_ret"], 0.0)
        strategy_annual = (1 + df["strategy_ret"].mean()) ** (252 / forward_days) - 1
        bh_annual = (1 + df["fwd_ret"].mean()) ** (252 / forward_days) - 1
    else:
        strategy_annual = 0
        bh_annual = 0

    return {
        "n_periods": len(df),
        "signal_ic": round(float(signal_ic), 4) if not np.isnan(signal_ic) else 0,
        "direction_match": round(float(direction_match), 4),
        "hit_rate_bull": round(float(hit_rate_bull), 4),
        "hit_rate_bear": round(float(hit_rate_bear), 4),
        "bull_accuracy": round(float(bull_accuracy), 4),
        "bear_accuracy": round(float(bear_accuracy), 4),
        "strategy_annual": round(float(strategy_annual), 4),
        "buyhold_annual": round(float(bh_annual), 4),
        "alpha_annual": round(float(strategy_annual - bh_annual), 4),
        "bull_count": int(bullish.shape[0]),
        "bear_count": int(bearish.shape[0]),
    }


# ── 主函数 ────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="T信号评估")
    parser.add_argument("--forward", type=int, default=20, help="前瞻天数")
    parser.add_argument("--threshold", type=float, default=0.0, help="信号阈值")
    args = parser.parse_args()

    log.info("=" * 60)
    log.info("T信号评估 (forward=%dd, threshold=%.2f)", args.forward, args.threshold)
    log.info("=" * 60)

    # 加载市场收益
    log.info("加载市场收益...")
    market_ret = load_market_returns()
    log.info("  %d 天, %s ~ %s", len(market_ret),
             market_ret.index[0].strftime("%Y-%m-%d"),
             market_ret.index[-1].strftime("%Y-%m-%d"))

    # 加载信号
    log.info("加载信号...")
    signals = load_signals()
    log.info("  %d 个信号", len(signals))

    if not signals:
        log.error("无信号")
        sys.exit(1)

    # 评估每个信号
    results: list[dict] = []
    for sig_name, sig_series in signals.items():
        log.info("评估: %s (%d天)", sig_name, len(sig_series))
        result = evaluate_signal(
            sig_series, market_ret,
            forward_days=args.forward,
            threshold=args.threshold,
        )
        result["name"] = sig_name
        result["source"] = sig_name.split(".")[0] if "." in sig_name else "unknown"
        results.append(result)

    # 按信号IC排序
    results.sort(key=lambda x: abs(x.get("signal_ic", 0)), reverse=True)

    # 打印
    log.info("\n%s", "=" * 100)
    log.info("  T信号评估结果 — forward %dd", args.forward)
    log.info("%s", "=" * 100)
    log.info("  %-35s %8s %8s %8s %8s %8s",
             "Signal", "IC", "方向一致", "牛准确", "熊准确", "年化alpha")
    log.info("  %s", "-" * 85)

    for r in results:
        if "error" in r:
            continue
        log.info("  %-35s %+8.4f %8.0f%% %8.0f%% %8.0f%% %+8.2f%%",
                 r["name"][:34],
                 r.get("signal_ic", 0),
                 r.get("direction_match", 0) * 100,
                 r.get("bull_accuracy", 0) * 100,
                 r.get("bear_accuracy", 0) * 100,
                 r.get("alpha_annual", 0) * 100)

    # 按来源汇总
    log.info("\n%s", "=" * 60)
    log.info("按来源汇总")
    log.info("%s", "=" * 60)
    sources: dict[str, list] = {}
    for r in results:
        if "error" not in r:
            sources.setdefault(r["source"], []).append(r)

    for src in sorted(sources.keys()):
        items = sources[src]
        avg_ic = np.nanmean([abs(r.get("signal_ic", 0)) for r in items if r.get("signal_ic")])
        avg_dm = np.mean([r.get("direction_match", 0) for r in items])
        log.info("  %s: %d信号, 平均|IC|=%.4f, 平均方向一致=%.0f%%",
                 src, len(items), avg_ic, avg_dm * 100)

    # 保存
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_file = OUT_DIR / "signal_registry.json"
    out_data = {
        "evaluated_at": pd.Timestamp.now().isoformat(),
        "forward_days": args.forward,
        "threshold": args.threshold,
        "n_signals": len([r for r in results if "error" not in r]),
        "signals": {r["name"]: r for r in results if "error" not in r},
    }
    out_file.write_text(
        json.dumps(out_data, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    log.info("\n保存: %s", out_file)


if __name__ == "__main__":
    main()
