"""投资建议：基于快照数据生成定投建议和推荐金额。"""

from __future__ import annotations

from core.config import FUND_CODE_TO_NAME, DEFAULT_DAILY_PURCHASE_LIMIT_OVERRIDES
from core.db import load_daily_snapshots, load_daily_factors, load_fund_risk_metrics, get_connection
from tools.macro_factors import fetch_china_pe, pe_cycle_signal, fetch_all_macro, ppi_cycle_signal, credit_cycle_signal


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

    # 短期动量微调：雪球1M排名差→打折，避免追涨杀跌
    risk = load_fund_risk_metrics(days=30)
    if not risk.empty:
        fund_risk = risk[risk["fund_code"] == fund_code.zfill(6)]
        if not fund_risk.empty:
            latest_risk = fund_risk.sort_values("run_date").iloc[-1]
            rank_1m = int(latest_risk.get("rank_1m", 0))
            if rank_1m > 0:
                if rank_1m > 120:  # 排名后 25%
                    suggested = round(suggested * 0.8, 0)
                    reasons.append(f"1M排名{rank_1m}/165偏后，建议金额×0.8")
                elif rank_1m <= 30:  # 排名前 18%
                    reasons.append(f"1M排名{rank_1m}/165靠前，维持金额不加（防追涨）")

    # A股估值周期微调：PE分位高→保守，低→积极
    try:
        pe_data = fetch_china_pe()
        pe_pctile = pe_data.get("pe_pctile_10y", 0.5)
        pe_signal = pe_cycle_signal(pe_pctile)
        if pe_pctile > 0.80:
            suggested = round(suggested * 0.8, 0)
            reasons.append(f"A股PE分位{pe_pctile:.0%}（{pe_signal}），建议×0.8")
        elif pe_pctile < 0.20:
            suggested = round(suggested * 1.2, 0)
            reasons.append(f"A股PE分位{pe_pctile:.0%}（{pe_signal}），建议×1.2")
        elif pe_pctile < 0.35:
            reasons.append(f"A股PE分位{pe_pctile:.0%}（{pe_signal}），估值偏低有利")
    except Exception:
        pass

    # 信用周期微调：宽信用→积极，紧信用→保守
    try:
        macro = fetch_all_macro()
        m2 = macro.get("china_m2", {})
        shrz = macro.get("china_shrz", {})
        m2_yoy = m2.get("m2_yoy", 0) if m2 else 0
        shrz_total = shrz.get("shrz_total", 0) if shrz else 0
        credit = credit_cycle_signal(m2_yoy, shrz_total)
        if credit == "宽信用":
            suggested = round(suggested * 1.1, 0)
            reasons.append(f"信用周期{credit}（M2 {m2_yoy:.1f}%），建议×1.1")
        elif credit == "紧信用":
            suggested = round(suggested * 0.9, 0)
            reasons.append(f"信用周期{credit}（M2 {m2_yoy:.1f}%），建议×0.9")
        elif credit != "中性":
            reasons.append(f"信用周期{credit}（M2 {m2_yoy:.1f}%）")

        ppi = macro.get("china_ppi", {})
        if ppi:
            ppi_yoy = ppi.get("ppi_yoy", 0)
            ppi_sig = ppi_cycle_signal(ppi_yoy)
            if ppi_sig in ("强通胀", "通缩"):
                suggested = round(suggested * 0.9, 0)
                reasons.append(f"PPI {ppi_yoy:.1f}%（{ppi_sig}），建议×0.9")
            elif ppi_sig != "中性":
                reasons.append(f"PPI {ppi_yoy:.1f}%（{ppi_sig}）")
    except Exception:
        pass

    # 新闻情绪微调：近7天舆情偏空→保守，偏多→积极
    try:
        conn = get_connection()
        rows = conn.execute(
            "SELECT AVG(sentiment_score), COUNT(*) FROM news_items "
            "WHERE news_date >= date('now', '-7 days') AND sentiment_score != 0"
        ).fetchone()
        conn.close()
        if rows and rows[1] >= 5:
            avg_sentiment = float(rows[0] or 0)
            news_count = int(rows[1])
            if avg_sentiment < -0.15:
                suggested = round(suggested * 0.9, 0)
                reasons.append(f"近{news_count}条新闻情绪偏空（{avg_sentiment:.2f}），建议×0.9")
            elif avg_sentiment > 0.15:
                suggested = round(suggested * 1.05, 0)
                reasons.append(f"近{news_count}条新闻情绪偏多（{avg_sentiment:.2f}），建议×1.05")
    except Exception:
        pass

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
