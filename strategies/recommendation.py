"""投资建议：基于快照数据生成定投建议和推荐金额。"""

from __future__ import annotations

from core.config import FUND_CODE_TO_NAME, DEFAULT_DAILY_PURCHASE_LIMIT_OVERRIDES
from core.db import load_daily_snapshots, load_daily_factors


def generate_recommendation(fund_code: str, lookback_days: int = 14) -> dict[str, object]:
    """基于近期 DB 快照数据生成投资建议。

    分析维度：
    1. 收益率趋势（近期日收益是改善还是恶化）
    2. 评分走势（执行评分是上升还是下降）
    3. 持仓成本变化（是否有持续加仓/减仓）
    4. 当前盈亏状态
    """
    fund_name = FUND_CODE_TO_NAME.get(fund_code, fund_code)
    snapshots = load_daily_snapshots(fund_code, days=lookback_days)

    result: dict[str, object] = {
        "fund_code": fund_code,
        "fund_name": fund_name,
        "suggestion": "",
        "confidence": 0.0,
        "reasons": [],
    }

    if snapshots.empty or len(snapshots) < 2:
        result["suggestion"] = "数据不足，维持当前策略"
        result["confidence"] = 0.3
        result["reasons"] = ["快照数据不足2天，无法分析趋势"]
        return result

    latest = snapshots.iloc[-1]
    reasons: list[str] = []

    # 1. 收益率趋势
    recent_returns = snapshots["daily_return_pct"].tail(7)
    avg_return = float(recent_returns.mean()) if len(recent_returns) >= 3 else 0.0
    return_trend = "改善" if avg_return > 0 else "恶化" if avg_return < -0.001 else "平稳"

    # 2. 评分走势
    recent_scores = snapshots["execution_score"].tail(7)
    score_now = float(latest["execution_score"])
    score_7d_ago = float(snapshots["execution_score"].iloc[max(0, len(snapshots) - 7)])
    score_trend = "上升" if score_now > score_7d_ago + 3 else "下降" if score_now < score_7d_ago - 3 else "平稳"

    # 3. 持仓成本变化
    cost_now = float(latest["total_cost"])
    cost_7d_ago = float(snapshots["total_cost"].iloc[max(0, len(snapshots) - 7)])
    cost_change = cost_now - cost_7d_ago
    if cost_change > 10:
        cost_action = "持续加仓"
    elif cost_change < -10:
        cost_action = "持续减仓"
    else:
        cost_action = "仓位稳定"

    # 4. 盈亏状态
    pnl_pct = float(latest.get("cumulative_return_pct", 0))
    market_value = float(latest["market_value"])
    total_cost = float(latest["total_cost"])

    # 综合判断
    bullish_signals = 0
    bearish_signals = 0

    if return_trend == "改善":
        bullish_signals += 1
        reasons.append(f"近7日收益率趋势改善（均值{avg_return:+.2%}）")
    elif return_trend == "恶化":
        bearish_signals += 1
        reasons.append(f"近7日收益率趋势恶化（均值{avg_return:+.2%}）")

    if score_trend == "上升":
        bullish_signals += 1
        reasons.append(f"执行评分上升（{score_7d_ago:.0f}→{score_now:.0f}）")
    elif score_trend == "下降":
        bearish_signals += 1
        reasons.append(f"执行评分下降（{score_7d_ago:.0f}→{score_now:.0f}）")

    if pnl_pct < -0.05:
        reasons.append(f"当前浮亏{pnl_pct:.1%}，注意风险")
        bearish_signals += 1
    elif pnl_pct > 0.05:
        reasons.append(f"当前浮盈{pnl_pct:.1%}，可考虑部分止盈")
        bullish_signals += 1

    if cost_action == "持续加仓":
        reasons.append(f"近7日净加仓{cost_change:+.0f}元")
    elif cost_action == "持续减仓":
        reasons.append(f"近7日净减仓{cost_change:+.0f}元")

    # 生成建议
    net_signal = bullish_signals - bearish_signals
    if net_signal >= 2:
        suggestion = "积极：市场信号向好，可适度增加投入"
        confidence = 0.7
    elif net_signal >= 1:
        suggestion = "偏多：信号偏正面，维持或小幅加仓"
        confidence = 0.6
    elif net_signal <= -2:
        suggestion = "防御：多重风险信号，建议减少投入或观望"
        confidence = 0.7
    elif net_signal <= -1:
        suggestion = "偏空：信号偏负面，维持最低定投或暂停"
        confidence = 0.6
    else:
        suggestion = "中性：信号混杂，维持当前策略"
        confidence = 0.5

    # 根据评分微调
    if score_now < 30:
        suggestion += "（评分极低，恐慌区间可能是加仓机会）"
    elif score_now > 75:
        suggestion += "（评分过高，注意估值风险）"

    result["suggestion"] = suggestion
    result["confidence"] = confidence
    result["reasons"] = reasons
    result["latest_score"] = score_now
    result["latest_pnl_pct"] = pnl_pct
    result["return_trend"] = return_trend
    result["score_trend"] = score_trend
    result["cost_action"] = cost_action
    result["market_value"] = market_value
    result["total_cost"] = total_cost

    # ── 建议定投金额 ──────────────────────────────────────────────────────
    base_amount = DEFAULT_DAILY_PURCHASE_LIMIT_OVERRIDES.get(fund_code, 10.0)
    factors = load_daily_factors(fund_code, days=1)
    regime = "normal"
    if not factors.empty:
        regime = str(factors.iloc[-1].get("score_regime", "normal"))

    regime_mult = {"panic": 2.0, "normal": 1.0, "strong_bull": 0.3}.get(regime, 1.0)
    if score_now < 20:
        score_mult = 2.0
    elif score_now < 35:
        score_mult = 1.5
    elif score_now < 50:
        score_mult = 1.0
    elif score_now < 65:
        score_mult = 0.5
    else:
        score_mult = 0.0

    suggested = round(base_amount * regime_mult * score_mult, 0)
    min_amount = {"012922": 10.0, "021842": 10.0}.get(fund_code, 10.0)
    if 0 < suggested < min_amount:
        suggested = min_amount
    result["suggested_amount"] = suggested
    result["score_regime"] = regime
    result["base_amount"] = base_amount
    return result


def print_recommendation(rec: dict[str, object]) -> None:
    """打印投资建议。"""
    fund_name = rec.get("fund_name", "")
    fund_code = rec.get("fund_code", "")
    print(f"\n{'='*50}")
    print(f"投资建议 | {fund_name}（{fund_code}）")
    print(f"{'='*50}")
    print(f"  建议: {rec.get('suggestion', '')}")
    print(f"  信心度: {rec.get('confidence', 0):.0%}")
    print(f"{'─'*50}")
    print(f"  最新评分: {rec.get('latest_score', 0):.1f}")
    print(f"  累计盈亏: {rec.get('latest_pnl_pct', 0):+.2%}")
    print(f"  收益趋势: {rec.get('return_trend', '未知')}")
    print(f"  评分趋势: {rec.get('score_trend', '未知')}")
    print(f"  仓位变化: {rec.get('cost_action', '未知')}")
    print(f"  当前市值: {rec.get('market_value', 0):.2f} 元")
    print(f"  持仓成本: {rec.get('total_cost', 0):.2f} 元")
    print(f"{'─'*50}")
    print(f"  分析依据:")
    for r in rec.get("reasons", []):
        print(f"    - {r}")
    print(f"{'='*50}\n")
