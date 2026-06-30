"""晨间简报：开盘前读取最新因子值，输出信号摘要。

不做任何拉取/计算，纯读取已有数据，适合9:00前快速查看。

用法：
    python scripts/morning_brief.py
    python scripts/morning_brief.py --date 2026-06-29  # 指定日期
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date, timedelta
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR

sys.stdout.reconfigure(encoding="utf-8")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

FACTOR_DIR = DATA_DIR / "factor" / "daily"
IC_DIR = DATA_DIR / "factor" / "ic"


def load_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text("utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def find_latest(target_date: str) -> tuple[str, dict[str, dict]]:
    """找到target_date及之前最近有数据的日期，返回(日期, 因子字典)。"""
    dt = date.fromisoformat(target_date)
    for _ in range(7):  # 最多回溯7天
        ds = dt.isoformat()
        factors: dict[str, dict] = {}

        # 政策（平铺格式，date在第一位）
        f = FACTOR_DIR / f"{ds}.json"
        d = load_json(f)
        if d:
            factors["policy"] = {k: v for k, v in d.items()
                                 if k != "date" and isinstance(v, (int, float))}

        # 研报热力
        f = FACTOR_DIR / "report_heat" / f"{ds}.json"
        d = load_json(f)
        if d:
            factors["report_heat"] = {k: v for k, v in d.items()
                                      if k != "date" and isinstance(v, (int, float))}

        # 评级动量
        f = FACTOR_DIR / "report_momentum" / f"{ds}.json"
        d = load_json(f)
        if d:
            factors["report_momentum"] = {k: v for k, v in d.items()
                                           if k != "date" and isinstance(v, (int, float))}

        # 市场
        f = FACTOR_DIR / "market" / f"{ds}.json"
        d = load_json(f)
        if d:
            factors["market"] = {k: v for k, v in d.items()
                                 if k != "date" and isinstance(v, (int, float))}

        if factors:
            return ds, factors
        dt -= timedelta(days=1)

    return target_date, {}


def load_ic_results() -> dict[str, dict] | None:
    """加载最近的IC测试结果。"""
    f = IC_DIR / "ic_rolling_test.json"
    return load_json(f)


def classify_signal(factors: dict[str, dict]) -> tuple[str, list[str]]:
    """基于因子值判断市场信号。"""
    signals: list[str] = []
    score = 0

    # 政策信号
    p = factors.get("policy", {})
    ps = p.get("policy_total_score", 0)
    if ps > 5:
        signals.append(f"政策强信号 (score={ps:.1f})")
        score += 2
    elif ps > 2:
        signals.append(f"政策偏多 (score={ps:.1f})")
        score += 1
    elif ps < -2:
        signals.append(f"政策偏空 (score={ps:.1f})")
        score -= 1

    pr = p.get("policy_real_count", 0)
    pf = p.get("policy_fake_count", 0)
    if pr > pf:
        signals.append(f"真政策({pr}) > 假政策({pf})")
        score += 1
    elif pf > pr:
        signals.append(f"假政策({pf}) > 真政策({pr})")
        score -= 1

    # 研报信号
    h = factors.get("report_heat", {})
    br = h.get("bull_ratio", 0.5)
    rc = h.get("report_count", 0)
    if rc > 0:
        if br > 0.8:
            signals.append(f"研报强烈看多 ({br:.0%}, {rc}篇)")
            score += 1
        elif br < 0.3:
            signals.append(f"研报看空 ({br:.0%}, {rc}篇)")
            score -= 1

    # 市场信号
    m = factors.get("market", {})
    mom5 = m.get("momentum_5d", 0)
    vol = m.get("volatility_20d", 0)
    adv = m.get("advance_ratio", 0.5)
    rsi = m.get("market_rsi", 50)

    if mom5 > 0.02:
        signals.append(f"5日动量强 (+{mom5:.2%})")
        score += 1
    elif mom5 < -0.02:
        signals.append(f"5日动量弱 ({mom5:.2%})")
        score -= 1

    if vol > 0.3:
        signals.append(f"波动率偏高 ({vol:.1%})")
    elif vol < 0.15:
        signals.append(f"波动率偏低 ({vol:.1%})")

    if rsi > 70:
        signals.append(f"市场超买 (RSI={rsi:.0f})")
    elif rsi < 30:
        signals.append(f"市场超卖 (RSI={rsi:.0f})")

    # 综合判断
    if score >= 3:
        verdict = "强烈看多"
    elif score >= 1:
        verdict = "偏多"
    elif score <= -3:
        verdict = "强烈看空"
    elif score <= -1:
        verdict = "偏空"
    else:
        verdict = "中性"

    return verdict, signals


def main() -> None:
    parser = argparse.ArgumentParser(description="晨间简报")
    parser.add_argument("--date", type=str, default=date.today().isoformat(),
                        help="日期 (YYYY-MM-DD)")
    args = parser.parse_args()

    ds, factors = find_latest(args.date)
    if not factors:
        log.error("无因子数据")
        sys.exit(1)

    log.info("=" * 50)
    log.info("  晨间简报 %s", ds)
    log.info("=" * 50)

    verdict, signals = classify_signal(factors)
    log.info("\n综合信号: %s", verdict)
    for s in signals:
        log.info("  • %s", s)

    log.info("\n%s", "─" * 50)

    if "policy" in factors:
        p = factors["policy"]
        log.info("政策: score=%.2f  composite=%.2f  真=%d  假=%d",
                 p.get("policy_total_score", 0), p.get("policy_composite_score", 0),
                 p.get("policy_real_count", 0), p.get("policy_fake_count", 0))

    if "report_heat" in factors:
        h = factors["report_heat"]
        log.info("研报: %d篇  看多比=%.0f%%  共识=%.2f  EPS均值=%.3f",
                 h.get("report_count", 0), h.get("bull_ratio", 0) * 100,
                 h.get("consensus_score", 0), h.get("eps_mean", 0))

    if "report_momentum" in factors:
        m = factors["report_momentum"]
        log.info("动量: 升级=%d  降级=%d  新覆盖=%d  共识=%d",
                 m.get("rating_upgrades", 0), m.get("rating_downgrades", 0),
                 m.get("new_coverage_count", 0), m.get("consensus_count", 0))

    if "market" in factors:
        m = factors["market"]
        log.info("市场: mom5d=%+.2f%%  mom20d=%+.2f%%  vol=%.1f%%  RSI=%.0f  涨幅=%.0f%%",
                 m.get("momentum_5d", 0) * 100, m.get("momentum_20d", 0) * 100,
                 m.get("volatility_20d", 0) * 100, m.get("market_rsi", 50),
                 m.get("advance_ratio", 0) * 100)

    ic = load_ic_results()
    if ic:
        results = ic.get("results", {})
        top5 = sorted(results.items(),
                      key=lambda x: abs(x[1].get("mean_ic", 0)),
                      reverse=True)[:5]
        if top5:
            log.info("\nTop-5因子 (|IC|):")
            for name, info in top5:
                log.info("  %s: IC=%+.4f  ICIR=%.2f", name, info["mean_ic"], info["icir"])


if __name__ == "__main__":
    main()
